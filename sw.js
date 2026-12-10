const prefix = `fulltaur-shell:${self.registration.scope}:`;
const cacheName = `${prefix}v9`;
const shell = ['./', './index.html', './style.css', './app.js', './model.js',
  './manifest.webmanifest', './assets/icon-192.png', './assets/icon-512.png', './assets/process.webp'];

self.addEventListener('install', event => {
  event.waitUntil(caches.open(cacheName).then(cache => cache.addAll(shell)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys
    .filter(key => key.startsWith(prefix) && key !== cacheName)
    .map(key => caches.delete(key)))));
});

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET' || !shell.some(path => new URL(path, self.registration.scope).href === request.url)) return;
  event.respondWith(caches.open(cacheName).then(async cache => {
    if (request.mode === 'navigate') {
      try {
        const response = await fetch(request);
        if (response.ok) return response;
      } catch {
        // The cached shell is available offline.
      }
      return cache.match('./index.html');
    }
    return await cache.match(request) || fetch(request);
  }));
});
