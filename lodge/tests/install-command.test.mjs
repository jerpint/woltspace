// The Install Lodge command in the dock's command menu (InstallCommand, src/InstallSuggestion.tsx), in a disposable DOM.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM, ResourceLoader } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const SAFARI =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15";
const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/",
  resources: new ResourceLoader({ userAgent: SAFARI }),
});
for (const key of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "localStorage"])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
dom.window.ResizeObserver = globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
dom.window.HTMLElement.prototype.scrollIntoView = () => {};
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const { Command } = await import("cmdk");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { InstallCommand } = await vite.ssrLoadModule("/src/InstallSuggestion.tsx");
await vite.close();

test("Safari reads how; the browser's prompt is used once, from the command", async (t) => {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let closed = 0;
  await act(async () =>
    root.render(
      React.createElement(
        Command,
        { label: "test" },
        React.createElement(InstallCommand, { className: "", done: () => closed++ }),
      ),
    ),
  );
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  const item = () => host.querySelector("[cmdk-item]");
  assert.match(item().textContent, /Install Lodge/);
  assert.match(item().textContent, /Add to Dock/);
  await act(async () => item().dispatchEvent(new MouseEvent("click", { bubbles: true })));
  assert.equal(closed, 0); // Safari: nothing to run, the menu stays open on the line

  let prompted = 0;
  const offer = new Event("beforeinstallprompt", { cancelable: true });
  offer.prompt = async () => {
    prompted++;
  };
  await act(async () => window.dispatchEvent(offer));
  assert.match(item().textContent, /in its own window/);
  await act(async () => item().dispatchEvent(new MouseEvent("click", { bubbles: true })));
  assert.equal(prompted, 1);
  assert.equal(closed, 1);
  assert.match(item().textContent, /Add to Dock/); // the prompt is spent: back to Safari's line
});
