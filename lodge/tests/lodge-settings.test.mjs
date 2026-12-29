// LodgeSettings.tsx: the lodge's own settings (default engine, a model for each size, idle sessions, flags to read).
// The real component in a disposable DOM, a fake fetch standing in for the connector's two calls.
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

let settings = {
  default: "claude",
  harnesses: [
    {
      id: "claude",
      label: "Claude Code",
      emoji: "",
      icon: "",
      freeform_model: false,
      experimental: false,
      tier_picker: true,
      models: { raccoon: "opus", beaver: "sonnet", otter: "sonnet" },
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
      tier_picker: false,
      models: {},
      catalog: [],
    },
  ],
  idle_timeout_seconds: 14400,
  flags: [{ title: "Chat mirror", flag: "chat_mirror.enabled", state: "on", source: "woltspace.json", note: "" }],
};
let refuse = "";
const posts = [];
globalThis.fetch = async (url, init) => {
  if (String(url) !== "/api/lodge/settings") throw new Error(`unexpected ${url}`);
  if (init?.method !== "POST") return { ok: true, status: 200, json: async () => settings, headers: new Headers() };
  const patch = JSON.parse(init.body).settings;
  posts.push(patch);
  if (refuse) return { ok: false, status: 400, json: async () => ({ error: refuse }), headers: new Headers() };
  // the lodge keeps it: the next read says so
  if ("harness" in patch) settings = { ...settings, default: patch.harness };
  if ("idle_timeout_seconds" in patch) settings = { ...settings, idle_timeout_seconds: patch.idle_timeout_seconds };
  if ("tier" in patch)
    settings = {
      ...settings,
      harnesses: settings.harnesses.map((h) =>
        h.id === patch.tier.harness ? { ...h, models: { ...h.models, [patch.tier.size]: patch.tier.model } } : h,
      ),
    };
  return { ok: true, status: 200, json: async () => ({ ok: true }), headers: new Headers() };
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { LodgeSettingsBody, idleWords } = await vite.ssrLoadModule("/src/LodgeSettings.tsx");
await vite.close();

async function mount(t) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(LodgeSettingsBody)));
  await flush();
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}
async function click(el) {
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await flush();
}
async function flush() {
  await act(async () => await new Promise((r) => setTimeout(r)));
}
const pill = (host, words) => [...host.querySelectorAll("button")].find((b) => b.textContent.trim() === words);

test("it shows what the lodge has: the default engine, a model for each size, the idle time", async (t) => {
  const host = await mount(t);
  assert.equal(pill(host, "Claude Code").getAttribute("aria-pressed"), "true");
  assert.equal(pill(host, "OpenCode · experimental").getAttribute("aria-pressed"), "false");
  const selects = [...host.querySelectorAll("select")];
  assert.deepEqual(
    selects.map((s) => [s.getAttribute("aria-label"), s.value]),
    [
      ["Claude Code, Raccoon", "opus"],
      ["Claude Code, Beaver", "sonnet"],
      ["Claude Code, Otter", "sonnet"],
    ],
  ); // only an engine with a model for each size is listed
  assert.equal(pill(host, "4 hours").getAttribute("aria-pressed"), "true");
  assert.match(host.textContent, /1 flags/);
  assert.match(host.textContent, /chat_mirror\.enabled/);
});

test("picking another engine saves it, and the sheet shows what the lodge then says", async (t) => {
  const host = await mount(t);
  posts.length = 0;
  await click(pill(host, "OpenCode · experimental"));
  assert.deepEqual(posts, [{ harness: "opencode" }]);
  assert.equal(pill(host, "OpenCode · experimental").getAttribute("aria-pressed"), "true");
  assert.match(host.textContent, /OpenCode is now the lodge default\./);
  await click(pill(host, "OpenCode · experimental")); // the one in force: nothing to save
  assert.equal(posts.length, 1);
});

test("a refused change says why and leaves the choice as it was", async (t) => {
  const host = await mount(t);
  posts.length = 0;
  refuse = "unknown harness: claude";
  t.after(() => {
    refuse = "";
  });
  await click(pill(host, "Claude Code"));
  assert.equal(posts.length, 1);
  assert.match(host.textContent, /unknown harness: claude/);
  assert.equal(pill(host, "Claude Code").getAttribute("aria-pressed"), "false");
});

test("a model for one size is one change", async (t) => {
  const host = await mount(t);
  posts.length = 0;
  const otter = host.querySelector('select[aria-label="Claude Code, Otter"]');
  otter.value = "opus";
  await act(async () => otter.dispatchEvent(new Event("change", { bubbles: true })));
  await flush();
  assert.deepEqual(posts, [{ tier: { harness: "claude", size: "otter", model: "opus" } }]);
  assert.match(host.textContent, /Claude Code otters now start on Opus\./);
});

test("the idle time: a preset, never, and a number of your own", async (t) => {
  const host = await mount(t);
  posts.length = 0;
  await click(pill(host, "1 day"));
  await click(pill(host, "Never"));
  assert.deepEqual(posts, [{ idle_timeout_seconds: 86400 }, { idle_timeout_seconds: null }]);
  assert.match(host.textContent, /Idle sessions will stay open\./);
  await click(pill(host, "Custom…"));
  assert.equal(posts.length, 2); // nothing is saved until a number is set
  const amount = host.querySelector('input[aria-label="How long"]');
  const set = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
  await act(async () => {
    set.call(amount, "3");
    amount.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const unit = host.querySelector('select[aria-label="Hours or days"]');
  unit.value = "86400";
  await act(async () => unit.dispatchEvent(new Event("change", { bubbles: true })));
  await act(async () =>
    host.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })),
  );
  await flush();
  assert.deepEqual(posts[2], { idle_timeout_seconds: 259200 });
  assert.equal(pill(host, "3 days").getAttribute("aria-pressed"), "true"); // its own choice in the row now
});

test("a time in words", () => {
  assert.equal(idleWords(3600), "1 hour");
  assert.equal(idleWords(7200), "2 hours");
  assert.equal(idleWords(86400), "1 day");
  assert.equal(idleWords(129600), "36 hours");
});
