// Keeps the last working copy of the application itself, so a phone without a connection shows Loci and not a dinosaur.
// Files, names and answers of the server are never kept here.

const CACHE = 'loci-2';

self.addEventListener('install', event => event.waitUntil(caches.open(CACHE).then(cache => cache.add('/')).then(() => self.skipWaiting())));

self.addEventListener('activate', event => event.waitUntil(
  caches.keys().then(names => Promise.all(names.filter(name => name !== CACHE).map(name => caches.delete(name)))).then(() => self.clients.claim()),
));

self.addEventListener('fetch', event => {
  const address = new URL(event.request.url);
  const ours = address.origin === location.origin && (address.pathname === '/' || address.pathname.startsWith('/static/') || address.pathname === '/favicon.svg');
  if (event.request.method !== 'GET' || !ours) return;
  event.respondWith(fetch(event.request).then(response => {
    if (response.ok && !response.redirected) { const copy = response.clone(); event.waitUntil(caches.open(CACHE).then(cache => cache.put(event.request, copy))); }
    return response;
  }).catch(async problem => { const kept = await caches.match(event.request); if (kept) return kept; throw problem; }));
});
