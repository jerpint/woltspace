// Tray.tsx (AppsSheet / AppDetail): turning an exposure switch ON (Tailscale, Cloudflare, or public Share)
// opens an "Are you sure?" confirmation window before calling /api/apps/change, while turning exposure OFF applies right away.
import assert from "node:assert/strict";
import test from "node:test";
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
for (const key of GLOBALS) {
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
}
window.matchMedia = () => ({
  matches: false,
  media: "",
  addEventListener() {},
  removeEventListener() {},
});
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let currentApps = [];
const changeCalls = [];
globalThis.fetch = async (url, init) => {
  const u = String(url);
  if (u === "/api/apps") {
    return { ok: true, status: 200, json: async () => ({ apps: currentApps }), headers: new Headers() };
  }
  if (u === "/api/apps/change") {
    const body = JSON.parse(init?.body || "{}");
    changeCalls.push(body);
    const found = currentApps.find((a) => a.name === body.name) || currentApps[0];
    const next = { ...found };
    if (body.change === "tailnet_on") next.tailnet = true;
    if (body.change === "tailnet_off") next.tailnet = false;
    if (body.change === "cloudflare_on") next.cloudflare = true;
    if (body.change === "cloudflare_off") {
      next.cloudflare = false;
      next.shared = undefined;
    }
    if (body.change === "share") {
      next.cloudflare = true;
      next.shared = "https://woodshop.example.test/s/abc123";
    }
    if (body.change === "unshare") next.shared = undefined;
    if (body.change === "local") {
      next.tailnet = false;
      next.cloudflare = false;
      next.shared = undefined;
    }
    return { ok: true, status: 200, json: async () => ({ app: next }), headers: new Headers() };
  }
  return { ok: true, status: 200, json: async () => ({}), headers: new Headers() };
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { AppsSheet } = await vite.ssrLoadModule("/src/Tray.tsx");
await vite.close();

async function flush() {
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
  });
}

async function click(el) {
  assert.ok(el, "expected button to exist");
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

async function openDetail(t, appOverrides = {}) {
  changeCalls.length = 0;
  currentApps = [
    {
      name: "woodshop",
      description: "Tracks lumber, cuts and the weekly plan.",
      emoji: "🪵",
      keeper: "birch",
      running: true,
      url: "https://woodshop.example.test/",
      port: 4006,
      cloudflare: false,
      tailnet: false,
      guests: 0,
      ...appOverrides,
    },
  ];
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(AppsSheet, { onOpen: () => {}, onClose: () => {} }));
  });
  t.after(async () => {
    await act(async () => {
      root.unmount();
    });
    host.remove();
  });
  await flush();
  const manage = host.querySelector('[aria-label="woodshop: manage"]');
  await click(manage);
  await flush();
  return host;
}

function findConfirmDialog() {
  return [...document.querySelectorAll('[role="dialog"]')].find((d) => d.textContent?.includes("Are you sure?"));
}

function findButton(container, label) {
  return [...container.querySelectorAll("button")].find((b) => b.textContent?.trim() === label);
}

test("turning Tailscale ON asks first with port, cookies and tailscale serve details; Cancel sends nothing, Confirm sends tailnet_on", async (t) => {
  const host = await openDetail(t, { tailnet: false, cloudflare: false, port: 4006 });

  await click(findButton(host, "Tailscale"));
  await flush();
  assert.equal(changeCalls.length, 0, "no API call before confirmation");

  let dialog = findConfirmDialog();
  assert.ok(dialog, "confirmation dialog opened");
  assert.ok(!host.contains(dialog), "dialog renders in a portal above the sheet");
  assert.match(dialog.textContent, /Are you sure\?/);
  assert.match(dialog.textContent, /woodshop/);
  assert.match(dialog.textContent, /:4006/);
  assert.match(dialog.textContent, /without signing in/);
  assert.match(dialog.textContent, /share cookies/);
  assert.match(dialog.textContent, /tailscale serve --https=4006/);

  await click(findButton(dialog, "Cancel"));
  await flush();
  assert.equal(changeCalls.length, 0, "Cancel sends zero API calls");
  assert.equal(findConfirmDialog(), undefined, "dialog closed on Cancel");

  await click(findButton(host, "Tailscale"));
  await flush();
  dialog = findConfirmDialog();
  assert.ok(dialog);
  await click(findButton(dialog, "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "tailnet_on" }]);
  assert.equal(findConfirmDialog(), undefined, "dialog closed after Confirm");
});

test("turning Cloudflare ON asks first, with and without saved guests, and only calls cloudflare_on when confirmed", async (t) => {
  const host = await openDetail(t, { cloudflare: false, guests: 0 });

  await click(findButton(host, "Cloudflare"));
  await flush();
  assert.equal(changeCalls.length, 0);
  const dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /Are you sure\?/);
  assert.match(dialog.textContent, /Cloudflare address for whoever can open this Lodge/);
  assert.doesNotMatch(dialog.textContent, /saved guest/);

  await act(async () => {
    dialog.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  });
  await flush();
  assert.equal(changeCalls.length, 0, "Escape closes dialog with zero API calls");
  assert.equal(findConfirmDialog(), undefined);
});

test("turning Cloudflare ON with saved guests warns that saved guests regain access right away", async (t) => {
  const host = await openDetail(t, { cloudflare: false, guests: 2 });

  await click(findButton(host, "Cloudflare"));
  await flush();
  assert.equal(changeCalls.length, 0);
  const dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /2 saved guests will also regain access right away\./);

  await click(findButton(dialog, "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "cloudflare_on" }]);
  assert.equal(findConfirmDialog(), undefined);
});

test("clicking Share asks first about the public link; Cancel sends nothing, Share link sends share", async (t) => {
  const host = await openDetail(t, { cloudflare: true, shared: undefined, running: true });

  await click(findButton(host, "Share"));
  await flush();
  assert.equal(changeCalls.length, 0);
  let dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /Are you sure\?/);
  assert.match(dialog.textContent, /Anyone on the internet with the link/);
  assert.match(dialog.textContent, /without signing in/);

  await click(findButton(dialog, "Cancel"));
  await flush();
  assert.equal(changeCalls.length, 0);
  assert.equal(findConfirmDialog(), undefined);

  await click(findButton(host, "Share"));
  await flush();
  dialog = findConfirmDialog();
  await click(findButton(dialog, "Share link"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "share" }]);
  assert.equal(findConfirmDialog(), undefined);
});

test("turning exposure OFF (tailnet_off, cloudflare_off, unshare, local) applies right away without a confirmation popup", async (t) => {
  const host = await openDetail(t, {
    tailnet: true,
    cloudflare: true,
    shared: "https://woodshop.example.test/s/abc123",
  });

  await click(findButton(host, "Stop sharing"));
  await flush();
  assert.equal(findConfirmDialog(), undefined);
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "unshare" });

  await click(findButton(host, "Tailscale"));
  await flush();
  assert.equal(findConfirmDialog(), undefined);
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "tailnet_off" });

  await click(findButton(host, "Cloudflare"));
  await flush();
  assert.equal(findConfirmDialog(), undefined);
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "cloudflare_off" });

  // Re-open with Tailscale on so Local only triggers "local" immediately
  const host2 = await openDetail(t, { tailnet: true, cloudflare: false });
  await click(findButton(host2, "Local only"));
  await flush();
  assert.equal(findConfirmDialog(), undefined);
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "local" }]);
});
