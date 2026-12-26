// Network-only. Never intercept API calls or keep an offline copy of a cabinet.
// Normal worker lifecycle leaves existing windows and unfinished forms intact.
self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.mode !== 'navigate' || !request.url.startsWith(self.registration.scope)) return;
  event.respondWith(
    fetch(request, { cache: 'no-store' }).catch(
      () =>
        new Response('УРУСОВ · Нет связи с сервером. Проверь интернет и обнови страницу.', {
          status: 503,
          headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store' },
        }),
    ),
  );
});
