// Keeps the app itself on the device, so a counter opens without internet.
// The build fills in the file list and a version that changes with every release.
const CACHE = 'app-__VERSION__';
const FILES = __FILES__;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(FILES.map((file) => new Request(file, { cache: 'reload' }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== location.origin) return;
  const file = event.request.mode === 'navigate' && url.pathname === '/' ? '/' : url.pathname;
  if (!FILES.includes(file)) return;
  event.respondWith(
    caches.open(CACHE).then((cache) => cache.match(file)).then((hit) => hit ?? fetch(event.request)),
  );
});
