// Cache only the public student shell. Never intercept API, admin or third-party requests.
const root = self.registration.scope;
const prefix = "studybuddy-shell-" + root + "-";
const version = prefix + "22";
const url = path => new URL(path, root).href;
const assets = [
  "index.html", "privacy.html", "manifest.webmanifest", "theme.js?v=1", "config.js?v=15",
  "style.css?v=22", "study.js?v=1", "app.js?v=22", "pwa.js?v=1",
  "logo/favicon.svg", "logo/logo-icon.svg", "logo/logo-icon-white.svg",
  "logo/app-180.png", "logo/app-192.png", "logo/app-512.png"
].map(url);

self.addEventListener("install", event => {
  event.waitUntil(caches.open(version).then(cache =>
    cache.addAll(assets.map(path => new Request(path, { cache: "reload" })))));
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith(prefix) && key !== version) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET" || request.headers.has("Authorization")) return;
  const target = new URL(request.url);
  if (request.mode === "navigate") target.search = "";
  const key = target.href === root ? url("index.html") : target.href;
  if (!assets.includes(key)) return;
  event.respondWith((async () => {
    const cache = await caches.open(version);
    if (request.mode === "navigate") {
      try {
        const response = await fetch(request);
        if (response.ok || response.status < 500) return response;
      } catch { /* Use the public shell while offline. */ }
    }
    return (await cache.match(key)) || fetch(request);
  })());
});

self.addEventListener("push", event => {
  const alerts = {
    message: ["New message", "A friend sent you a message.", "chats"],
    request: ["Friend request", "You have a new friend request.", "chats"],
    invitation: ["Study invitation", "You’ve been invited to study together.", "study"],
    room: ["Study room", "There’s a new message in a study room.", "study"]
  };
  let kind;
  try { kind = event.data.json().kind; } catch { return; }
  if (!Object.hasOwn(alerts, kind)) return;
  const [title, body, section] = alerts[kind];
  event.waitUntil(self.registration.showNotification(title, {
    body, icon: url("logo/app-192.png"), tag: "studybuddy-" + kind, data: { section }
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const section = event.notification.data.section === "study" ? "study" : "chats";
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({ type: "window" });
    const app = windows.find(client => [root, url("index.html")].includes(client.url.split(/[?#]/)[0]));
    if (app) {
      await app.focus();
      app.postMessage({ type: "open-section", section });
    } else {
      await self.clients.openWindow(url("#" + section));
    }
  })());
});
