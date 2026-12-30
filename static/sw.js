const CACHE_NAME = "pokemonpilot-v2";
const PRECACHE_URLS = [
  "/",
  "/offline",
  "/static/theme.css",
  "/static/theme.js",
  "/static/format-selector.css",
  "/static/format-selector.js",
  "/static/fuzzy-suggest.js",
  "/static/local-teams.js",
  "/static/manifest.json",
  "/static/art/captain-pikachu-3d.png",
  "/static/art/icon-192.png",
];

self.addEventListener("install", event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(PRECACHE_URLS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", event => {
  event.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", event => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  // Never cache live API, SSE, WebSocket, or auth requests
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/auth/") || url.pathname.startsWith("/ws/")) {
    return;
  }

  // Static assets: cache-first with background refresh
  if (url.origin === self.location.origin && url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(req).then(cached => {
        const net = fetch(req).then(resp => {
          if (resp && resp.ok) {
            const copy = resp.clone();
            caches.open(CACHE_NAME).then(c => c.put(req, copy));
          }
          return resp;
        }).catch(() => cached);
        return cached || net;
      })
    );
    return;
  }

  // Navigation pages: network-first, offline fallback page when disconnected
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req).catch(() => caches.match(req).then(r => r || caches.match("/offline")))
    );
  }
});
