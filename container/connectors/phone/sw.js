self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("push", event => {
  if (!event.data) return;
  const item = event.data.json();
  event.waitUntil((async () => {
    const pages = await self.clients.matchAll({type: "window", includeUncontrolled: true});
    if (pages.some(page => page.visibilityState === "visible")) return;
    await self.registration.showNotification(item.title, {
      body: item.body, tag: item.id, data: {id: item.id, thread: item.thread}
    });
  })());
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  const {id, thread} = event.notification.data;
  const url = new URL("./", self.registration.scope);
  url.hash = new URLSearchParams({m: id, t: thread || id}).toString();
  event.waitUntil((async () => {
    const pages = await self.clients.matchAll({type: "window"});
    if (!pages.length) return self.clients.openWindow(url.href);
    pages[0].postMessage({type: "open", url: url.href});
    return pages[0].focus();
  })());
});
