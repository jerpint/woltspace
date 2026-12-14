// WoltSettings.tsx: a wolt's card Settings (rename, engine, model) and its read-only Memory. Real React components
// in a disposable DOM, a fake fetch standing in for the connector's three calls.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
const GLOBALS = [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "localStorage",
  "Element",
  "KeyboardEvent",
  "CustomEvent",
  "FocusEvent",
  "MutationObserver",
  "NodeFilter",
  "getComputedStyle",
  "DocumentFragment",
  "location",
];
for (const key of GLOBALS)
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const HARNESSES = {
  default: "claude",
  harnesses: [
    {
      id: "claude",
      label: "Claude Code",
      emoji: "🪨",
      icon: "",
      freeform_model: false,
      experimental: false,
      catalog: [
        { id: "opus", label: "Opus" },
        { id: "sonnet", label: "Sonnet" },
      ],
    },
    {
      id: "opencode",
      label: "OpenCode",
      emoji: "",
      icon: "",
      freeform_model: true,
      experimental: true,
      catalog: [],
    },
  ],
};
const MEMORY = {
  identity: "# rocky\nI'm rocky.",
  context: "Fixing the deck.",
  context_lines: 10,
  learnings: "Sand first.",
  learnings_lines: 2,
  archive: ["old.md"],
};
let harnesses = HARNESSES;
const calls = [];
globalThis.fetch = async (url, init) => {
  const u = String(url);
  calls.push([init?.method || "GET", u, init?.body]);
  if (u.startsWith("/api/harnesses"))
    return { ok: true, status: 200, json: async () => harnesses, headers: new Headers() };
  if (u.startsWith("/api/wolt/memory"))
    return { ok: true, status: 200, json: async () => MEMORY, headers: new Headers() };
  if (u.startsWith("/api/wolts/settings"))
    return {
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        display_name: "",
        harness: "claude",
        model: "opus",
        applies: "next session",
        note: "Applies from the next session.",
      }),
      headers: new Headers(),
    };
  return { ok: true, status: 200, json: async () => ({}), headers: new Headers() };
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { WoltSettings, WoltMemory } = await vite.ssrLoadModule("/src/WoltSettings.tsx");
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
async function flush() {
  await act(async () => await new Promise((r) => setTimeout(r)));
}

const ROCKY = { wolt: "rocky", owner: "owner@example.com", creature: "raccoon" };

test("Settings fetches the engines and lights up the wolt's own, with no model pinned", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  assert.match(host.textContent, /Claude Code/);
  assert.match(host.textContent, /OpenCode · experimental/);
  const claude = [...host.querySelectorAll("button")].find((b) => b.textContent.includes("Claude Code"));
  assert.equal(claude.getAttribute("aria-pressed"), "true"); // the lodge's default, since rocky pins none
  const opus = [...host.querySelectorAll("button")].find((b) => b.textContent === "Opus");
  assert.equal(opus.getAttribute("aria-pressed"), "false"); // no model pinned either
});

test("picking a model sends the engine's own id and shows what the lodge says applies", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const opus = [...host.querySelectorAll("button")].find((b) => b.textContent === "Opus");
  await click(opus);
  await flush();
  const [method, url, body] = calls.at(-1);
  assert.equal(method, "POST");
  assert.equal(url, "/api/wolts/settings");
  assert.deepEqual(JSON.parse(body), { wolt: "rocky", settings: { model: "opus" } });
  assert.match(host.textContent, /Applies from the next session\./);
});

const setInputValue = (input, value) => {
  Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
};

test("renaming to the folder name clears the override", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  await click(host.querySelector("form button[type=submit]")); // the box already starts at "rocky", its folder name
  await flush();
  const [, , body] = calls.findLast(([m, u]) => m === "POST" && u === "/api/wolts/settings");
  assert.deepEqual(JSON.parse(body), { wolt: "rocky", settings: { display_name: "" } });
});

test("renaming to a new name sends it as typed", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const input = host.querySelector("input[aria-label='Name']");
  await act(async () => setInputValue(input, "Rocky Raccoon"));
  await click(host.querySelector("form button[type=submit]"));
  await flush();
  const [, , body] = calls.findLast(([m, u]) => m === "POST" && u === "/api/wolts/settings");
  assert.deepEqual(JSON.parse(body), { wolt: "rocky", settings: { display_name: "Rocky Raccoon" } });
});

test("a wolt pinned to a free-text engine gets its own model box", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: { ...ROCKY, harness: "opencode" } }));
  await flush();
  assert.ok(host.querySelector("input[aria-label='Custom provider/model']"));
  const opencode = [...host.querySelectorAll("button")].find((b) => b.textContent.includes("OpenCode"));
  assert.equal(opencode.getAttribute("aria-pressed"), "true");
});

test("Settings labels its three fields", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const labels = [...host.querySelectorAll("span")].map((s) => s.textContent);
  assert.ok(labels.includes("Name"));
  assert.ok(labels.includes("Engine"));
  assert.ok(labels.includes("Model"));
});

test("says 'lodge default' plainly when the picker gives no per-tier default to resolve", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  assert.match(host.textContent, /Model: lodge default/);
  const opus = [...host.querySelectorAll("button")].find((b) => b.textContent === "Opus");
  assert.equal(opus.getAttribute("aria-pressed"), "false"); // no guessing which pill that is
});

test("an unpinned model lights the lodge's resolved per-tier default, honestly", async (t) => {
  harnesses = {
    ...HARNESSES,
    harnesses: HARNESSES.harnesses.map((h) => (h.id === "claude" ? { ...h, models: { raccoon: "opus" } } : h)),
  };
  t.after(() => {
    harnesses = HARNESSES;
  });
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const opus = [...host.querySelectorAll("button")].find((b) => b.textContent.includes("Opus"));
  assert.equal(opus.getAttribute("aria-pressed"), "true");
  assert.match(opus.textContent, /lodge default/);
  assert.doesNotMatch(host.textContent, /Model: lodge default/); // the pill already says so
});

test("changing the engine asks first, naming it and its session, before sending anything", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const before = calls.length;
  const opencode = [...host.querySelectorAll("button")].find((b) => b.textContent.includes("OpenCode"));
  await click(opencode);
  await flush();
  assert.equal(calls.length, before); // nothing sent yet, only asked
  assert.match(document.body.textContent, /Run rocky on OpenCode \(experimental\)\?/);
  assert.match(document.body.textContent, /Applies from its next session\./);
  const run = [...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Run");
  await click(run);
  await flush();
  const [method, url, body] = calls.at(-1);
  assert.equal(method, "POST");
  assert.equal(url, "/api/wolts/settings");
  assert.deepEqual(JSON.parse(body), { wolt: "rocky", settings: { harness: "opencode" } });
});

test("cancelling the engine prompt sends nothing", async (t) => {
  const host = await mount(t, React.createElement(WoltSettings, { w: ROCKY }));
  await flush();
  const before = calls.length;
  const opencode = [...host.querySelectorAll("button")].find((b) => b.textContent.includes("OpenCode"));
  await click(opencode);
  await flush();
  const cancel = [...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Cancel");
  await click(cancel);
  await flush();
  assert.equal(calls.length, before);
  assert.doesNotMatch(document.body.textContent, /Run rocky on OpenCode/);
});

test("Memory shows the three texts and the archive list, nothing editable", async (t) => {
  const host = await mount(t, React.createElement(WoltMemory, { w: ROCKY }));
  await flush();
  assert.match(host.textContent, /Identity/);
  assert.match(host.textContent, /I'm rocky\./);
  assert.match(host.textContent, /Context/);
  assert.match(host.textContent, /10 lines/);
  assert.match(host.textContent, /old\.md/);
  assert.equal(host.querySelectorAll("input, textarea").length, 0);
});
