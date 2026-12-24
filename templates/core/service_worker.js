/* Wachbuch service worker – read-only shell cache, no write queue. */
const CACHE_VERSION = "{{ sw_version }}";
const SHELL_CACHE = `rwsth-shell-${CACHE_VERSION}`;
const PAGE_CACHE = `rwsth-pages-${CACHE_VERSION}`;
const OFFLINE_URL = "{{ offline_url }}";
const SHELL_ASSETS = {{ shell_assets|safe }};

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS.concat([OFFLINE_URL])))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== SHELL_CACHE && key !== PAGE_CACHE)
          .map((key) => caches.delete(key))
      )
    ).then(() => self.clients.claim())
  );
});

function isReadNavigation(request) {
  return request.mode === "navigate" && request.method === "GET";
}

function isStaticAsset(url) {
  return url.pathname.startsWith("/static/");
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  if (request.method !== "GET") {
    return;
  }

  if (url.pathname === "/service-worker.js") {
    return;
  }

  if (isStaticAsset(url)) {
    event.respondWith(
      caches.open(SHELL_CACHE).then(async (cache) => {
        const cached = await cache.match(request);
        if (cached) {
          return cached;
        }
        const response = await fetch(request);
        if (response.ok) {
          cache.put(request, response.clone());
        }
        return response;
      })
    );
    return;
  }

  if (!isReadNavigation(request)) {
    return;
  }

  event.respondWith(
    fetch(request)
      .then(async (response) => {
        // no-store (Chat, Post) darf auch hier nicht liegen bleiben.
        if (response.ok && !/no-store/i.test(response.headers.get("Cache-Control") || "")) {
          const cache = await caches.open(PAGE_CACHE);
          cache.put(request, response.clone());
        }
        return response;
      })
      .catch(async () => {
        const cached = await caches.match(request);
        if (cached) {
          return cached;
        }
        return caches.match(OFFLINE_URL);
      })
  );
});

self.addEventListener("message", (event) => {
  if (event.origin && event.origin !== self.location.origin) {
    return;
  }
  if (event.data && event.data.type === "CLEAR_CACHES") {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((key) => caches.delete(key))))
    );
  }
});

self.addEventListener("push", (event) => {
  let payload = { title: "Wachbuch", body: "Neue dringende Übergabe", url: "/uebergaben/?ansicht=dringend" };
  try {
    if (event.data) {
      payload = Object.assign(payload, event.data.json());
    }
  } catch (_error) {
    /* ignore malformed payloads */
  }
  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      data: { url: payload.url || "/" },
      badge: "/static/core/icons/icon-192.png",
      icon: "/static/core/icons/icon-192.png",
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = (event.notification.data && event.notification.data.url) || "/";
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((windowClients) => {
      for (const client of windowClients) {
        if ("focus" in client) {
          client.navigate(target);
          return client.focus();
        }
      }
      if (clients.openWindow) {
        return clients.openWindow(target);
      }
      return undefined;
    })
  );
});
