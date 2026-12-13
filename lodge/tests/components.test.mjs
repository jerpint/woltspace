// Real React components in a disposable DOM. No lodge, network, or saved data.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
// the last ones are what a dialog needs under it (Radix: focus, presence, scroll lock)
const GLOBALS = ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "localStorage"];
GLOBALS.push(
  "Element",
  "KeyboardEvent",
  "CustomEvent",
  "FocusEvent",
  "MutationObserver",
  "NodeFilter",
  "getComputedStyle",
  "DocumentFragment",
  "location", // React.tsx reads it through relay.ts
);
for (const key of GLOBALS)
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
// a component listening on the window itself (bare addEventListener), as the message cards do for Escape
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { PageTile, LinkAsk } = await vite.ssrLoadModule("/src/Page.tsx");
const { useSide, setSide } = await vite.ssrLoadModule("/src/side.ts");
const { Reactions } = await vite.ssrLoadModule("/src/React.tsx");
await vite.close();

async function mount(t, element) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}
async function click(el) {
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
}

test("a page tile shows its title and opens that page", async (t) => {
  const opened = [];
  const host = await mount(
    t,
    React.createElement(PageTile, {
      m: { page: { id: "page-1", title: "A page", line: "A note", v: 3 } },
      ctx: { openPage: (id) => opened.push(id) },
    }),
  );
  assert.match(host.textContent, /A page/);
  assert.match(host.textContent, /page · v3/);
  await click(host.querySelector("button"));
  assert.deepEqual(opened, ["page-1"]);
});

test("the link prompt shows the destination and cancel closes it", async (t) => {
  let closed = 0;
  const host = await mount(
    t,
    React.createElement(LinkAsk, { url: "https://example.org/a?q=1", close: () => closed++ }),
  );
  assert.equal(host.querySelector('[role="dialog"]'), null); // it is drawn over the page, not inside the screen that asked
  const dialog = document.querySelector('[role="dialog"]');
  assert.match(dialog.textContent, /example\.org/);
  assert.ok(dialog.contains(document.activeElement), "focus starts inside the dialog");
  const link = dialog.querySelector("a");
  assert.equal(link.href, "https://example.org/a?q=1");
  assert.equal(link.target, "_blank");
  assert.equal(link.rel, "noopener noreferrer");
  await click(dialog.querySelector("button"));
  assert.equal(closed, 1);
  await act(async () =>
    dialog.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })),
  );
  assert.equal(closed, 2, "Escape closes it");
});

test("who reacted opens over the page, keeps its taps from the message, and Escape closes it", async (t) => {
  const reacted = [];
  let tapsOnMessage = 0;
  const ctx = {
    me: "me@example.org",
    react: (id, emoji) => reacted.push([id, emoji]),
    reactions: () => [
      { who: "p:me@example.org", emoji: "👍" },
      { who: "w:rocky", emoji: "🎉" },
    ],
    person: (email) => ({ name: email, color: "#888", email }),
  };
  const host = await mount(
    t,
    React.createElement(
      "div",
      { onClick: () => tapsOnMessage++ },
      React.createElement(Reactions, { m: { id: "m1" }, ctx, mine: false }),
    ),
  );
  await click(host.querySelector("button"));
  const dialog = document.querySelector('[role="dialog"]');
  assert.equal(
    dialog.getAttribute("aria-labelledby") &&
      document.getElementById(dialog.getAttribute("aria-labelledby")).textContent,
    "Who reacted",
  );
  assert.ok(!host.contains(dialog), "drawn over the page");
  assert.ok(dialog.contains(document.activeElement), "focus starts inside the dialog");
  const before = tapsOnMessage;
  await click([...dialog.querySelectorAll("button")].find((b) => /Tap to remove/.test(b.textContent)));
  assert.deepEqual(reacted, [["m1", ""]]);
  assert.equal(tapsOnMessage, before, "a tap in the card does not reach the message");
  await act(async () =>
    dialog.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })),
  );
  assert.equal(document.querySelector('[role="dialog"]'), null, "Escape closes it");
});

// Exercise the actual shared React store with two simultaneous subscribers, as a dock and a tray do.
test("side memory updates subscribers and keeps other chats separate", async (t) => {
  function Side({ thread }) {
    const value = useSide(thread);
    return React.createElement("output", { "data-thread": thread }, JSON.stringify(value));
  }
  const host = await mount(
    t,
    React.createElement(
      React.Fragment,
      null,
      React.createElement(Side, { thread: "chat-a", key: "a1" }),
      React.createElement(Side, { thread: "chat-a", key: "a2" }),
      React.createElement(Side, { thread: "chat-b", key: "b" }),
    ),
  );
  await act(async () => setSide("chat-a", { at: "p:plan", off: ["old"] }));
  assert.deepEqual(
    [...host.querySelectorAll("[data-thread=chat-a]")].map((e) => JSON.parse(e.textContent)),
    [
      { at: "p:plan", off: ["old"] },
      { at: "p:plan", off: ["old"] },
    ],
  );
  assert.deepEqual(JSON.parse(host.querySelector("[data-thread=chat-b]").textContent), {});
  await act(async () => setSide("chat-b", { at: "site" }));
  assert.deepEqual(JSON.parse(localStorage.getItem("lodge-side")), {
    "chat-a": { at: "p:plan", off: ["old"] },
    "chat-b": { at: "site" },
  });
});
