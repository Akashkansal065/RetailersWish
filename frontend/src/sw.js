// Keeps the app itself on the device, so a counter opens without internet.
// The build fills in the file list and a version that changes with every release.
const CACHE = 'app-__VERSION__';
const FILES = __FILES__;
const LANGUAGES = __LANGUAGES__; // The files of each language, kept only where it is used.

/** The files of the language that this device used until now. */
async function spoken() {
  const names = (await Promise.all((await caches.keys()).map(async (name) => (await caches.open(name)).keys()))).flat().map((one) => new URL(one.url).pathname);
  return Object.entries(LANGUAGES).flatMap(([code, files]) => (names.some((name) => name.startsWith(`/assets/${code}-`)) ? files : []));
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    Promise.all([caches.open(CACHE), spoken()])
      .then(([cache, more]) => cache.addAll([...FILES, ...more].map((file) => new Request(file, { cache: 'reload' }))))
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
  const word = Object.values(LANGUAGES).some((files) => files.includes(file));
  if (!word && !FILES.includes(file)) return;
  event.respondWith(caches.open(CACHE).then(async (cache) => {
    const hit = await cache.match(file);
    if (hit) return hit;
    const answer = await fetch(event.request);
    if (word && answer.ok) await cache.put(file, answer.clone());
    return answer;
  }));
});
