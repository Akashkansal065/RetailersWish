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

  const env = { ...process.env, DATABASE_URL: `postgresql://${name}:test@127.0.0.1/${name}`, INSECURE_COOKIES: '1' };
  const child = spawn(`${backend}/.venv/bin/uvicorn`, ['app.main:app', '--port', String(port), '--log-level', 'warning'], { cwd: backend, env, stdio: 'inherit' });
  const url = `http://localhost:${port}`;
  for (let tries = 0; ; tries++) {
    if (await fetch(`${url}/api/health`).then((answer) => answer.ok, () => false)) break;
    if (tries > 100) throw new Error('The server did not start');
    await new Promise((done) => setTimeout(done, 100));
  }
  return {
    url,
    sql: (text) => sql(name, text),
    async stop() {
      const closed = new Promise((done) => child.once('exit', done));
      child.kill();
      await closed;
      sql('postgres', `DROP DATABASE ${name} WITH (FORCE)`);
      sql('postgres', `DROP ROLE ${name}`);
    },
  };
}
