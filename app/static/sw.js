/* আড্ডামেলা (AddaMela) v4.1.0 service worker.
   Caches only the app shell. Pages are network-first.
   /api/ and /ws/ are NEVER cached. */
const CACHE = "addamela-v4.1.0";
const SHELL = ["/", "/static/app.css?v=4.1.0",
  ...["fun", "call", "ride", "tong", "features", "shield"].map((f) => `/static/${f}.js?v=4.1.0`), "/static/icon.svg", "/manifest.webmanifest"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => Promise.allSettled(SHELL.map((url) => cache.add(url))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  let url;
  try { url = new URL(req.url); } catch (_) { return; }
  if (url.origin !== self.location.origin) return;
  // Never cache API or WebSocket traffic.
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) return;

  const isPage = req.mode === "navigate" ||
    (req.headers.get("accept") || "").includes("text/html");
  if (isPage) {
    // Network-first for pages, shell as offline fallback.
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok && url.pathname === "/") {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put("/", copy)).catch(() => {});
          }
          return res;
        })
        .catch(async () => (await caches.match(req)) || (await caches.match("/")) ||
          new Response("Offline — internet চালু করে আবার চেষ্টা করুন।",
            { status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" } }))
    );
    return;
  }

  // Static assets: stale-while-revalidate.
  event.respondWith(
    caches.match(req).then((cached) => {
      const network = fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE).then((cache) => cache.put(req, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => cached);
      return cached || network;
    })
  );
});

self.addEventListener("push", (event) => {
  let title = "আড্ডামেলা";
  let body = "Guest join করেছেন!";
  try {
    if (event.data) {
      const d = event.data.json();
      title = d.title || title;
      body = d.body || d.message || body;
    }
  } catch (_) {
    try { body = event.data.text() || body; } catch (_) {}
  }
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: "/static/icon.svg",
      badge: "/static/icon.svg",
      data: { url: "/" },
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if ("focus" in client) return client.focus();
      }
      if (self.clients.openWindow) return self.clients.openWindow(target);
    })
  );
});
