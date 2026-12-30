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
let connectors = {
  address: { mode: "named", url: "https://lodge.example" },
  connectors: [
    { name: "phone", enabled: true, state: "running", error: "" },
    { name: "telegram", enabled: true, state: "backoff", error: "token rejected" },
  ],
};
const restarts = [];
globalThis.fetch = async (url, init) => {
  if (String(url) === "/api/lodge/connectors")
    return { ok: true, status: 200, json: async () => connectors, headers: new Headers() };
  if (String(url) === "/api/lodge/connectors/restart") {
    restarts.push(JSON.parse(init.body).name);
    connectors = {
      ...connectors,
      connectors: connectors.connectors.map((c) =>
        c.name === restarts.at(-1) ? { ...c, state: "running", error: "" } : c,
      ),
    };
    return { ok: true, status: 200, json: async () => ({ ok: true }), headers: new Headers() };
  }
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
const { LodgeConnectors } = await vite.ssrLoadModule("/src/LodgeConnectors.tsx");
await vite.close();

async function mount(t, props) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(LodgeSettingsBody, props)));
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

async function mountConnectors(t, props) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(LodgeConnectors, props)));
  await flush();
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}
const button = (host, words, nth = 0) =>
  [...host.querySelectorAll("button")].filter((b) => b.textContent.trim() === words)[nth];

test("connectors: the address, each one's state, and the chat apps not connected yet", async (t) => {
  const host = await mountConnectors(t, {});
  assert.match(host.textContent, /Cloudflare/);
  assert.match(host.textContent, /https:\/\/lodge\.example · permanent address/);
  assert.match(host.textContent, /Lodge app/); // the app's own connector, by a name a person knows
  assert.match(host.textContent, /token rejected/); // a connector's last error is its line
  assert.match(host.textContent, /Slack/);
  assert.match(host.textContent, /Not connected yet/);
  assert.equal(button(host, "Set up with a wolt"), undefined); // nobody to ask: no such button
  assert.equal([...host.querySelectorAll("button")].filter((b) => b.textContent.trim() === "Restart").length, 2);
});

test("connectors: a restart names one connector and the list is read again", async (t) => {
  const host = await mountConnectors(t, {});
  restarts.length = 0;
  await click(button(host, "Restart")); // the first row with one: Telegram (Slack is not connected, so has none)
  assert.deepEqual(restarts, ["telegram"]);
  assert.match(host.textContent, /Telegram restarted\./);
  assert.doesNotMatch(host.textContent, /token rejected/);
});

test("connectors: a wolt walks you through a setup, with the skill for it", async (t) => {
  const asked = [];
  const host = await mountConnectors(t, {
    wolts: [
      { wolt: "fang", owner: "o", creature: "wolf" },
      { wolt: "rocky", owner: "o", creature: "raccoon" },
    ],
    onAsk: (wolt, text) => asked.push([wolt, text]),
  });
  const slack = [...host.querySelectorAll("div")].find((d) => d.textContent.startsWith("Slack"));
  await click(button(slack, "Set up with a wolt")); // not connected yet
  assert.equal(asked.length, 1);
  assert.equal(asked[0][0], "rocky"); // a wolt that can work in the lodge, not a wolf
  assert.match(asked[0][1], /set up Slack/);
  assert.match(asked[0][1], /woltspace-setup-slack/);
  assert.ok(button(host, "Fix with a wolt")); // Cloudflare is connected: the same wolt can check it
});

test("the colours open from here, and say which theme is worn", async (t) => {
  let opened = 0;
  const host = await mount(t, { onColours: () => opened++ });
  await click(pill(host, "the lodge"));
  assert.equal(opened, 1);
});
