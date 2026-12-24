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
      const files = ['/', '/icon.svg', '/manifest.webmanifest', ...Object.keys(bundle)
        .filter((name) => name !== 'index.html').map((name) => `/${name}`)];
      const source = readFileSync('src/sw.js', 'utf8').replace('__FILES__', JSON.stringify(files));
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
  server: { proxy: { '/api': 'http://localhost:8000' } },
  test: { include: ['tests/*.test.ts'] },
} as Parameters<typeof defineConfig>[0]);
