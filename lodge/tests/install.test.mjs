// Installing the Lodge as an app (src/install.ts): which offer a browser gets, and the one-use prompt.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

// A browser just enough for install.ts: events on window, a display mode, and who the browser says it is.
const browser = { standalone: false, ua: "", touch: 0 };
const win = new EventTarget();
win.matchMedia = () => ({ matches: browser.standalone, addEventListener() {}, removeEventListener() {} });
Object.defineProperty(globalThis, "window", { value: win, configurable: true });
Object.defineProperty(globalThis, "navigator", {
  value: {
    get userAgent() {
      return browser.ua;
    },
    get maxTouchPoints() {
      return browser.touch;
    },
  },
  configurable: true,
});

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { installKind, installApp, watchInstall } = await vite.ssrLoadModule("/src/install.ts");
await vite.close();

const UA = {
  chrome:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  macSafari:
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
  iphone:
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1",
  firefox: "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
};
const as = (ua, more = {}) => Object.assign(browser, { standalone: false, touch: 0, ua }, more);
function offer() {
  let prompted = 0;
  const event = new Event("beforeinstallprompt", { cancelable: true });
  event.prompt = async () => {
    prompted++;
  };
  window.dispatchEvent(event);
  return { event, prompted: () => prompted };
}

test("a browser with nothing to offer gets nothing; Safari gets its own steps", () => {
  as(UA.chrome);
  assert.equal(installKind(), null);
  as(UA.firefox);
  assert.equal(installKind(), null);
  as(UA.macSafari);
  assert.equal(installKind(), "mac");
  as(UA.iphone);
  assert.equal(installKind(), "ios");
  as(UA.macSafari, { touch: 5 }); // an iPad says Macintosh
  assert.equal(installKind(), "ios");
});

test("the browser's prompt is kept, offered, and used once", async () => {
  as(UA.chrome);
  let heard = 0;
  const stop = watchInstall(() => heard++);
  const { event, prompted } = offer();
  assert.equal(event.defaultPrevented, true); // the browser's own bar is held back for our button
  assert.equal(heard, 1);
  assert.equal(installKind(), "prompt");
  installApp();
  installApp(); // a second click has nothing left to use
  await Promise.resolve();
  assert.equal(prompted(), 1);
  assert.equal(installKind(), null);
  assert.equal(heard, 2);
  stop();
});

test("once installed, or opened as the app, nothing is offered", () => {
  as(UA.chrome);
  offer();
  assert.equal(installKind(), "prompt");
  window.dispatchEvent(new Event("appinstalled"));
  assert.equal(installKind(), null);
  offer();
  as(UA.chrome, { standalone: true });
  assert.equal(installKind(), null);
  as(UA.iphone, { standalone: true });
  assert.equal(installKind(), null);
  installApp(); // clear the pending prompt for any later test
});
