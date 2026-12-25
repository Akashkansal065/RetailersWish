// Starts the real server on a new, empty database, for browser tests.
import { execFileSync, spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const backend = fileURLToPath(new URL('../../backend', import.meta.url));
export const PASSWORD = 'correct horse';

export async function startServer(port) {
  const name = `rw_screens_${randomBytes(5).toString('hex')}`;
  const admin = { ...process.env, ADMIN_DATABASE_URL: `postgresql:///${name}` };
  const sql = (database, text) => execFileSync('psql', ['-qtA', '-v', 'ON_ERROR_STOP=1', database, '-c', text], { encoding: 'utf8' }).trim();
  const run = (args, more = {}) => execFileSync('uv', ['run', ...args], { cwd: backend, env: admin, stdio: ['pipe', 'pipe', 'pipe'], ...more });
  sql('postgres', `CREATE DATABASE ${name}`);
  run(['alembic', 'upgrade', 'head']);
  sql('postgres', `CREATE ROLE ${name} LOGIN PASSWORD 'test' IN ROLE retailerswish_app`);
  run(['python', '-m', 'app.admin', 'create-business', '--code', 'asha-stores', '--name', 'Asha Stores', '--owner', 'Asha Rao', '--username', 'asha'],
    { input: `${PASSWORD}\n` });

  const env = {
    ...process.env, DATABASE_URL: `postgresql://${name}:test@127.0.0.1/${name}`, INSECURE_COOKIES: '1', SECRETS_KEY: '11'.repeat(32),
    PANEL_DATABASE_URL: `postgresql://${name}_panel:test@127.0.0.1/${name}`, RAZORPAY_API: `http://127.0.0.1:${port + 2}`,
    MSG91_API: `http://127.0.0.1:${port + 3}`, GOOGLE_AUTH_URL: `http://localhost:${port + 3}/google`, GOOGLE_TOKEN_URL: `http://127.0.0.1:${port + 3}/token`,
  };
  const children = [];
  async function serve(app, at) {
    children.push(spawn(`${backend}/.venv/bin/uvicorn`, [app, '--port', String(at), '--log-level', 'warning'], { cwd: backend, env, stdio: 'inherit' }));
    const url = `http://localhost:${at}`;
    for (let tries = 0; ; tries++) {
      if (await fetch(`${url}/api/health`).then((answer) => answer.ok, () => false)) return url;
      if (tries > 100) throw new Error('The server did not start');
      await new Promise((done) => setTimeout(done, 100));
    }
  }
  const url = await serve('app.main:app', port);
  return {
    url,
    /** The service's own panel, with one owner. */
    async panel(username) {
      sql('postgres', `CREATE ROLE ${name}_panel LOGIN PASSWORD 'test' IN ROLE retailerswish_panel`);
      run(['python', '-m', 'app.admin', 'panel-owner', '--username', username, '--name', 'Mayank'], { input: `${PASSWORD}\n` });
      return serve('app.panel.main:app', port + 1);
    },
    /** Another shop, for what two shops do together. */
    shop: (code, shop, owner, username) => run(['python', '-m', 'app.admin', 'create-business', '--code', code, '--name', shop, '--owner', owner, '--username', username], { input: `${PASSWORD}\n` }),
    sql: (text) => sql(name, text),
    /** What the nightly job does after its backup. */
    forget: () => run(['python', '-m', 'app.forget']),
    async stop() {
      await Promise.all(children.map((child) => new Promise((done) => { child.once('exit', done); child.kill(); })));
      sql('postgres', `DROP DATABASE ${name} WITH (FORCE)`);
      sql('postgres', `SET client_min_messages = warning; DROP ROLE IF EXISTS ${name}, ${name}_panel`);
    },
  };
}
