// For the tests of what stops while nobody is looking: a page in jsdom that can be hidden and shown, timers that are
// counted, and the vite server the components load through.
import { JSDOM } from "jsdom";

export function page(url = "https://lodge.example/") {
  const dom = new JSDOM("<!doctype html><html><body></body></html>", { url, pretendToBeVisual: true });
  const w = dom.window;
  let visible = true;
  Object.defineProperty(w.document, "visibilityState", { get: () => (visible ? "visible" : "hidden") });
  Object.defineProperty(w.document, "hidden", { get: () => !visible });
  w.matchMedia ||= () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  for (const key of [
    "window",
    "document",
    "navigator",
    "location",
    "localStorage",
    "HTMLElement",
    "Element",
    "Node",
    "Event",
    "CustomEvent",
    "MutationObserver",
    "Storage",
    "DocumentFragment",
  ])
    Object.defineProperty(globalThis, key, { value: w[key], configurable: true, writable: true });
  globalThis.getComputedStyle = w.getComputedStyle.bind(w);
  globalThis.addEventListener = w.addEventListener.bind(w);
  globalThis.removeEventListener = w.removeEventListener.bind(w);
  globalThis.dispatchEvent = w.dispatchEvent.bind(w);
  // one set of timers for the page and the test, so mock.timers moves both
  for (const key of ["setTimeout", "clearTimeout", "setInterval", "clearInterval"])
    w[key] = (...a) => globalThis[key](...a);
  globalThis.ResizeObserver = class {
    observe() {}
    disconnect() {}
  };
  globalThis.Image = class {}; // a picture that never arrives: nothing is painted on a canvas jsdom doesn't have
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;
  const show = (on) => {
    visible = on;
    w.document.dispatchEvent(new w.Event("visibilitychange"));
  };
  // the page goes out of sight or comes back and no event says so, as a phone that froze it can do
  const slip = (on) => {
    visible = on;
  };
  return { w, show, hide: () => show(false), slip };
}
