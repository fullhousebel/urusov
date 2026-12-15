const prefix = `fulltaur-shell:${self.registration.scope}:`;
const cacheName = `${prefix}v29`;
const shell = ['./', './index.html', './style.css?v=29', './app.js?v=29', './model.js?v=23', './trade.js?v=23',
  './manifest.webmanifest?v=19', './assets/icon-192.png?v=14', './assets/icon-512.png?v=14', './assets/icon-maskable-512.png?v=14', './assets/fonts/BebasNeue-Regular.ttf', './assets/fonts/BebasNeue-Bold.ttf', './assets/process-v28.webp', './assets/urusov-warehouse.webp', './assets/brand-mark.webp?v=12',
  './assets/photo-fbo-v24.webp', './assets/photo-home.webp', './assets/photo-icon-chats.webp', './assets/photo-icon-fbo.webp', './assets/photo-icon-home.webp', './assets/photo-icon-platforms.webp', './assets/photo-icon-stock.webp', './assets/photo-stock.webp'];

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
  const url = new URL(request.url);
  url.hash = '';
  const scope = new URL(self.registration.scope);
  const home = request.mode === 'navigate' && url.origin === scope.origin &&
    [scope.pathname, new URL('./index.html', scope).pathname].includes(url.pathname);
  if (request.method !== 'GET' || (!home && !shell.some(path => new URL(path, scope).href === url.href))) return;
  event.respondWith(caches.open(cacheName).then(async cache => {
    if (request.mode === 'navigate') {
      try {
        const response = await fetch(request, { cache: 'no-cache' });
        if (response.ok) return response;
      } catch {
        // The cached shell is available offline.
      }
      return cache.match('./index.html');
    }
    return await cache.match(request) || fetch(request);
  }));
});
