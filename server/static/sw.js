// Installs the app; every request still goes to the network, since the state lives on
// the server.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});

self.addEventListener("push", event => {
  const day = event.data?.text() || "today";
  event.waitUntil(self.registration.showNotification("Immersion", {
    body: "Two minutes of Spanish",
    icon: "/static/icon-192.png",
    tag: "immersion-daily-" + day,
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const url = new URL("/?daily=1", self.location.origin).href;
    const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const current = windows.find(client => client.url === url);
    if (current) return current.focus();
    return self.clients.openWindow(url);
  })());
});
