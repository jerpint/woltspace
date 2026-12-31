// A wolt's first choice is filled in as its pick; Allow and Deny are drawn alike.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/",
});
for (const key of [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "Element",
  "Node",
  "Event",
  "localStorage",
  "location",
  "MutationObserver",
])
  Object.defineProperty(globalThis, key, {
    value: dom.window[key],
    configurable: true,
  });
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true },
  appType: "custom",
  logLevel: "error",
});
const { Message } = await vite.ssrLoadModule("/src/Message.tsx");
await vite.close();

async function choices(t, text, later = []) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const m = { id: "m1", n: 1, kind: "wolt", wolt: "w", text, ts: 0 };
  const ctx = {
    me: "a@b.c",
    all: [m, ...later.map((text, i) => ({ id: `h${i}`, n: 2 + i, kind: "human", email: "a@b.c", thread: "m1", text }))],
    wolts: [],
    people: [],
    seen: {},
    view: () => {},
    sayIn: () => {},
    person: () => ({}),
    reactions: () => [],
    replies: () => [],
  };
  await act(async () => root.render(React.createElement(Message, { m, ctx })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  const buttons = [...host.querySelectorAll('[aria-label="Choices"] button')];
  return buttons.map((b) => b.getAttribute("style") + (b.disabled ? " disabled" : ""));
}

test("a wolt's first choice is filled in as its pick", async (t) => {
  const [first, second] = await choices(t, "Which?\nbuttons: merge it | wait");
  assert.notEqual(first, second);
});

test("Allow and Deny are drawn alike", async (t) => {
  const code = "\u200b\u200c\u200d\u2060".repeat(8); // as long as the lodge makes it
  const asked = `Permission needed: Bash\nbuttons: Allow${code} | Deny${code}`;
  const [allow, deny] = await choices(t, asked);
  assert.equal(allow, deny);
  assert.deepEqual(await choices(t, asked, ["wait, why?"]), [allow, deny], "your own words leave them usable");
  for (const style of await choices(t, asked, ["wait, why?", `Deny${code}`])) assert.match(style, / disabled$/);
});

// the command's box in a message, as drawn
async function box(t, text, meta) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const m = { id: "m2", n: 2, kind: "wolt", wolt: "w", text, ts: 0, ...(meta ? { meta } : {}) };
  const ctx = {
    me: "a@b.c",
    all: [m],
    wolts: [],
    people: [],
    seen: {},
    view: () => {},
    sayIn: () => {},
    person: () => ({}),
    reactions: () => [],
    replies: () => [],
  };
  await act(async () => root.render(React.createElement(Message, { m, ctx })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host.querySelector("pre");
}

test("a command you decide on is folded into view, not scrolled sideways", async (t) => {
  const long =
    "cat a.json; echo; sed -n '20,200p' site/index.html; echo -----; cat site/style.css; woltspace session board";
  const fence = "`".repeat(3);
  const asked = await box(
    t,
    ["Permission needed: Bash", fence, long, "second line", fence, "buttons: Allow | Deny"].join("\n"),
  );
  assert.match(asked.className, /whitespace-pre-wrap/);
  assert.doesNotMatch(asked.className, /overflow-x-auto/);
  assert.equal(asked.textContent, [long, "second line"].join("\n"), "every character, and its own line breaks");
  const waits = await box(t, ["Waiting for your approval in the terminal:", fence, long, fence].join("\n"), {
    via: "notify (terminal)",
  });
  assert.match(waits.className, /whitespace-pre-wrap/);
  const plain = await box(t, ["Here is the script:", fence, long, fence].join("\n"));
  assert.match(plain.className, /overflow-x-auto/, "other code keeps its lines, as before");
});
