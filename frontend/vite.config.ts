import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import react from '@vitejs/plugin-react';
import { defineConfig, type Plugin } from 'vite';

/** Writes sw.js with the list of built files, so the whole app works offline. */
function offlineFiles(): Plugin {
  return {
    name: 'offline-files',
    apply: 'build',
    generateBundle(_options, bundle) {
      // Only what the shop's own page needs. The service's panel never goes on a counter.
      const needed = new Set<string>();
      // The words of the other languages are large, so a device only keeps the one it uses.
      const languages: Record<string, string[]> = {};
      const add = (name: string, to = needed) => {
        const file = bundle[name];
        if (needed.has(name) || to.has(name) || !file || name.endsWith('.woff')) return; // Every browser that runs this reads .woff2.
        const code = to === needed && file.type === 'chunk' && /\/src\/(hi|gu|mr|ta)\.ts$/.exec(file.facadeModuleId ?? '')?.[1];
        if (code) {
          const own = new Set<string>();
          add(name, own);
          languages[code] = [...own].map((one) => `/${one}`);
          return;
        }
        to.add(name);
        if (file.type !== 'chunk') return;
        for (const one of [...file.imports, ...file.dynamicImports, ...(file.viteMetadata?.importedCss ?? []), ...(file.viteMetadata?.importedAssets ?? [])]) add(one, to);
      };
      for (const file of Object.values(bundle)) {
        if (file.type === 'chunk' && file.isEntry && file.facadeModuleId?.endsWith('/index.html')) add(file.fileName);
      }
      if (!needed.size || Object.keys(languages).length !== 4) throw new Error('The page for the shops or a language was not found in the build');
      const files = ['/', '/icon.svg', '/manifest.webmanifest', ...[...needed].map((name) => `/${name}`)];
      const source = readFileSync('src/sw.js', 'utf8').replace('__FILES__', JSON.stringify(files)).replace('__LANGUAGES__', JSON.stringify(languages));
      const version = createHash('sha256').update(source);
      for (const file of Object.values(bundle)) {
        version.update(file.type === 'chunk' ? file.code : file.source);
      }
      this.emitFile({
        type: 'asset',
        fileName: 'sw.js',
        source: source.replace('__VERSION__', version.digest('hex').slice(0, 12)),
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), offlineFiles()],
  build: { rollupOptions: { input: ['index.html', 'panel.html'] } },
  // To work on the panel: PANEL=1 npm run dev, then open /panel.html
  server: { proxy: { '/api': process.env.PANEL ? 'http://localhost:8001' : 'http://localhost:8000' } },
  test: { include: ['tests/*.test.ts'] },
} as Parameters<typeof defineConfig>[0]);
