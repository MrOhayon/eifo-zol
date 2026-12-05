// Minimal service worker: makes the app installable and lets it open offline, or on a slow network.
// Page and app code (HTML, CSS, app.js, classifier): network-first, but a network that hasn't answered the
// page within NET_TIMEOUT loses to the cache (C21).
// HTML and JS never drift apart:
//  - a page served from the cache gets its app code from the cache too;
//  - a page served from the network gets its app code from the network (cache only if that fails);
//  - the cache is only ever written as one version: the page and all app files together, never '/' alone.
// Icons and jsqr: cache-first. Never touches /api, /img, or the WebSocket.
const CACHE = 'shop-v3.10';
const NET_TIMEOUT = 2500;
const APP = ['/css/app.css', '/js/app.js', '/js/categories.js', '/js/category-data.js'];
const STATIC = ['/logo.svg', '/js/jsqr.js', '/manifest.webmanifest', '/icon-192.png', '/icon-512.png'];
const SHELL = ['/', ...APP, ...STATIC];

// clientId -> { src: 'cache' | 'net', at, html: Response | null, parts: Map(path -> Response) }
const loads = new Map();
function track(clientId, src, html) {
  if (!clientId) return;
  const now = Date.now();
  loads.forEach((v, k) => { if (now - v.at > 5 * 60 * 1000) loads.delete(k); });
  loads.set(clientId, { src, at: now, html, parts: new Map() });
}

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// write one consistent version: '/' plus every app file, all or nothing
function commit(html, parts) {
  return caches.open(CACHE).then(c => Promise.all([c.put('/', html), ...APP.map(u => c.put(u, parts.get(u)))])).catch(() => {});
}
// fetch the app files that belong with a network page we didn't use (the cache won the race)
function refreshWith(html) {
  return Promise.all(APP.map(u => fetch(u, { cache: 'no-cache' }).then(r => (r.ok ? r : Promise.reject(new Error(u))))))
    .then(list => commit(html, new Map(APP.map((u, i) => [u, list[i]]))))
    .catch(() => {});
}

function page(e, req) {
  const net = fetch(req);
  let src = null;
  // background: only when the cache won do we refresh, and then as one version
  e.waitUntil(net.then(res => {
    if (!res.ok) return null;
    const copy = res.clone();
    return new Promise(r => setTimeout(r, 0)).then(() => (src === 'cache' ? refreshWith(copy) : null));
  }).catch(() => {}));
  return new Promise(resolve => {
    const done = (res, from) => {
      if (src || !res) return;
      src = from;
      track(e.resultingClientId, from, from === 'net' && res.ok ? res.clone() : null);
      resolve(res);
    };
    const timer = setTimeout(() => { caches.match('/').then(hit => done(hit, 'cache')); }, NET_TIMEOUT);
    net.then(res => { clearTimeout(timer); done(res, 'net'); },
      () => { clearTimeout(timer); caches.match('/').then(hit => done(hit || Response.error(), 'cache')); });
  });
}

function appCode(e, req, key) {
  const load = e.clientId ? loads.get(e.clientId) : null;
  if (load && load.src === 'cache') return caches.match(key).then(hit => hit || fetch(req));
  if (load && load.src === 'net') {
    const net = fetch(req);
    e.waitUntil(net.then(res => {
      if (!res.ok) return null;
      load.parts.set(key, res.clone());
      if (load.html && APP.every(u => load.parts.has(u))) {
        const html = load.html; load.html = null;
        return commit(html, load.parts);
      }
      return null;
    }).catch(() => {}));
    return net.catch(() => caches.match(key));
  }
  // page source unknown (worker restarted, or no resultingClientId): network with the same deadline, no cache write
  return new Promise(resolve => {
    let settled = false;
    const done = (res) => { if (!settled && res) { settled = true; resolve(res); } };
    const net = fetch(req);
    const timer = setTimeout(() => { caches.match(key).then(done); }, NET_TIMEOUT);
    net.then(res => { clearTimeout(timer); done(res); }, () => { clearTimeout(timer); caches.match(key).then(hit => done(hit || Response.error())); });
  });
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/img/') || url.pathname === '/ws') return;

  const isPage = req.mode === 'navigate' || url.pathname === '/' || /^\/l\/[A-Za-z0-9_-]+$/.test(url.pathname);
  if (isPage) { e.respondWith(page(e, req)); return; }
  if (APP.includes(url.pathname)) { e.respondWith(appCode(e, req, url.pathname)); return; }
  if (STATIC.includes(url.pathname) || url.pathname === '/apple-touch-icon.png' || url.pathname === '/icon-maskable-512.png') {
    e.respondWith(caches.match(req).then(hit => hit || fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
      return res;
    })));
  }
});
