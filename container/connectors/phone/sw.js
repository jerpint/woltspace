self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
// The worker's scope is the whole address, and the Lodge shares that address with other pages (the earlier home, a
// wolt's site, an app). Only a window showing the Lodge itself counts as the Lodge: the page at the scope's own path.
const lodge = page => {
  try { return new URL(page.url).pathname === new URL(self.registration.scope).pathname; } catch { return false; }
};
self.addEventListener("push", event => {
  if (!event.data) return;
  const item = event.data.json();
  event.waitUntil((async () => {
    const pages = (await self.clients.matchAll({type: "window", includeUncontrolled: true})).filter(lodge);
    if (!item.room && pages.some(page => !new URL(page.url).searchParams.has("shellphone") && page.visibilityState === "visible")) return;
    await self.registration.showNotification(item.title, {
      body: item.body, tag: item.id, data: {id: item.id, thread: item.thread, shellphone: !!item.room}
    });
  })());
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  const {id, thread} = event.notification.data;
  const url = new URL("./", self.registration.scope);
  if (event.notification.data.shellphone && /^[a-f0-9]{32}$/.test(id)) {
    url.searchParams.set("shellphone", id);
    if (/^[a-f0-9]{32}$/.test(thread)) url.searchParams.set("thread", thread);
    event.waitUntil(self.clients.openWindow(url.href));
    return;
  }
  url.hash = new URLSearchParams({m: id, t: thread || id}).toString();
  event.waitUntil((async () => {
    const pages = (await self.clients.matchAll({type: "window"})).filter(lodge);
    if (!pages.length || new URL(pages[0].url).searchParams.has("shellphone")) return self.clients.openWindow(url.href);
    pages[0].postMessage({type: "open", url: url.href});
    return pages[0].focus();
  })());
});
