// Tray.tsx (AppsSheet / AppDetail) & classic /a/<app> (app-page.js): two-row tag controls
// (Where: Cloudflare, Tailscale, Local only; Who: Private, Shared · N, Public), confirmation dialogs
// before widening access or clearing guests, clear-before-unlock & partial-local-failure safety,
// and tappable one-sentence readiness tags ("1 step left", "No address yet", etc.).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
let nextWarning = "";
let nextError = null;
const changeCalls = [];
globalThis.fetch = async (url, init) => {
  const u = String(url);
  if (u === "/api/apps") {
    return { ok: true, status: 200, json: async () => ({ apps: currentApps }), headers: new Headers() };
  }
  if (u === "/api/apps/change") {
    const body = JSON.parse(init?.body || "{}");
    changeCalls.push(body);
    if (nextError) {
      const err = nextError;
      nextError = null;
      if (err.app) {
        currentApps = currentApps.map((a) => (a.name === err.app.name ? err.app : a));
      }
      return {
        ok: false,
        status: err.status,
        json: async () => (err.app ? { error: err.error, app: err.app } : { error: err.error }),
        headers: new Headers(),
      };
    }
    const found = currentApps.find((a) => a.name === body.name) || currentApps[0];
    const next = { ...found, shares: [...(found.shares || [])] };
    if (body.change === "tailnet_on") {
      next.tailnet = true;
      next.local_locked = false;
    }
    if (body.change === "tailnet_off") {
      next.tailnet = false;
      next.local_locked = !next.cloudflare;
    }
    if (body.change === "cloudflare_on") {
      next.cloudflare = true;
      next.local_locked = false;
    }
    if (body.change === "cloudflare_off") {
      next.cloudflare = false;
      next.shared = undefined;
      next.local_locked = !next.tailnet;
    }
    if (body.change === "share") {
      next.cloudflare = true;
      next.local_locked = false;
      next.shared = "https://woodshop.example.test/s/abc123";
    }
    if (body.change === "unshare") next.shared = undefined;
    if (body.change === "local") {
      next.tailnet = false;
      next.cloudflare = false;
      next.local_locked = true;
      next.shared = undefined;
    }
    if (body.change === "invite" && body.entry) {
      next.shares = [...new Set([...next.shares, body.entry.toLowerCase()])].sort();
      next.guests = next.shares.length;
    }
    if (body.change === "revoke" && body.entry) {
      next.shares = next.shares.filter((s) => s !== body.entry.toLowerCase());
      next.guests = next.shares.length;
    }
    if (body.change === "clear_shares") {
      next.shares = [];
      next.guests = 0;
    }
    currentApps = currentApps.map((a) => (a.name === next.name ? next : a));
    const warning = nextWarning;
    nextWarning = "";
    return {
      ok: true,
      status: 200,
      json: async () => (warning ? { ok: true, app: next, warning } : { ok: true, app: next }),
      headers: new Headers(),
    };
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

async function setInputValue(input, value) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
  await act(async () => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

async function mountSheet(t, appOverrides = {}) {
  changeCalls.length = 0;
  nextWarning = "";
  nextError = null;
  currentApps = [
    {
      name: "woodshop",
      description: "Tracks lumber, cuts and the weekly plan.",
      emoji: "🪵",
      keeper: "birch",
      running: true,
      url: "https://lodge.example.test/app/woodshop/",
      app_url: "https://woodshop.example.test",
      tunnel_domain: "example.test",
      access_status: "ok",
      access_ready: true,
      dns_ok: true,
      sharing_enabled: true,
      port: 4006,
      cloudflare: false,
      local_locked: true,
      tailnet: false,
      guests: 0,
      shares: [],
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
  return host;
}

async function openDetail(t, appOverrides = {}) {
  const host = await mountSheet(t, appOverrides);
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

test("Tailscale tag has no port in its label, exposes aria-pressed, asks before turning ON, and shows port under Where it lives", async (t) => {
  const host = await openDetail(t, { tailnet: false, cloudflare: false, port: 4006 });

  const tsBtn = findButton(host, "Tailscale");
  assert.ok(tsBtn, "Tailscale tag has plain label with no port");
  assert.equal(tsBtn.getAttribute("aria-pressed"), "false");
  assert.equal(findButton(host, "Local only")?.getAttribute("aria-pressed"), "true");

  await click(tsBtn);
  await flush();
  assert.equal(changeCalls.length, 0, "no API call before confirmation");

  let dialog = findConfirmDialog();
  assert.ok(dialog, "confirmation dialog opened");
  assert.match(dialog.textContent, /woodshop/);
  assert.match(dialog.textContent, /:4006/);
  assert.match(dialog.textContent, /without signing in/);
  assert.match(dialog.textContent, /share cookies/);
  assert.match(dialog.textContent, /tailscale serve --https=4006/);

  await click(findButton(dialog, "Cancel"));
  await flush();
  assert.equal(changeCalls.length, 0);
  assert.equal(findConfirmDialog(), undefined);

  await click(findButton(host, "Tailscale"));
  await flush();
  dialog = findConfirmDialog();
  await click(findButton(dialog, "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "tailnet_on" }]);
  assert.equal(findButton(host, "Tailscale")?.getAttribute("aria-pressed"), "true");
  assert.equal(findButton(host, "Local only")?.getAttribute("aria-pressed"), "false");
  assert.match(host.textContent, /Where it lives.*Tailscale port.*:4006/);
});

test("Private from Local only asks first, clears saved guests BEFORE unlocking Cloudflare, and keeps app locked if removal fails", async (t) => {
  const host = await openDetail(t, { cloudflare: false, guests: 0, shares: [] });

  await click(findButton(host, "Private"));
  await flush();
  assert.equal(changeCalls.length, 0);
  let dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /Cloudflare address for whoever can open this Lodge/);

  await act(async () => {
    dialog.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
  });
  await flush();
  assert.equal(changeCalls.length, 0, "Escape closes dialog with zero API calls");

  const hostSaved = await openDetail(t, {
    cloudflare: false,
    guests: 2,
    shares: ["a@example.com", "b@example.com"],
  });
  await click(findButton(hostSaved, "Private"));
  await flush();
  dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /removes a@example\.com, b@example\.com so only you can open it/);
  await click(findButton(dialog, "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [
    { name: "woodshop", change: "clear_shares" },
    { name: "woodshop", change: "cloudflare_on" },
  ]);
  assert.equal(currentApps[0].guests, 0);
  assert.equal(currentApps[0].cloudflare, true);

  // Negative test: if guest removal fails, Cloudflare MUST stay off
  const hostFail = await openDetail(t, {
    cloudflare: false,
    local_locked: true,
    guests: 1,
    shares: ["a@example.com"],
  });
  nextError = { status: 500, error: "could not clear guest list" };
  await click(findButton(hostFail, "Private"));
  await flush();
  await click(findButton(findConfirmDialog(), "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "clear_shares" }]);
  assert.equal(currentApps[0].cloudflare, false, "app stays locked when guest removal fails");
  assert.equal(findButton(hostFail, "Local only")?.getAttribute("aria-pressed"), "true");
  assert.match(hostFail.textContent, /could not clear guest list/);
});

test("Shared on a locked app with saved guests warns naming them before restoring access", async (t) => {
  const host = await openDetail(t, { cloudflare: false, guests: 2, shares: ["a@example.com", "b@example.com"] });

  await click(findButton(host, "Shared · 2"));
  await flush();
  assert.equal(changeCalls.length, 0);
  const dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /2 saved guests \(a@example\.com, b@example\.com\) will regain access right away\./);

  await click(findButton(dialog, "Turn on"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "cloudflare_on" }]);
  assert.equal(findButton(host, "Shared · 2")?.getAttribute("aria-pressed"), "true");
});

test("Public asks first, respects sharing_enabled=false, and Public -> Private unshares BEFORE clearing saved guests (fail-closed)", async (t) => {
  const offHost = await openDetail(t, { cloudflare: true, local_locked: false, sharing_enabled: false });
  await click(findButton(offHost, "Public"));
  await flush();
  assert.equal(findConfirmDialog(), undefined);
  assert.equal(changeCalls.length, 0);
  assert.match(offHost.textContent, /Ask a wolt: turn on public app links\./);

  const host = await openDetail(t, { cloudflare: true, local_locked: false, shared: undefined, running: true });
  await click(findButton(host, "Public"));
  await flush();
  let dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(dialog.textContent, /Anyone on the internet with the link/);
  assert.doesNotMatch(dialog.textContent, /saved guest/);
  await click(findButton(dialog, "Make public"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "share" }]);
  assert.equal(findButton(host, "Public")?.getAttribute("aria-pressed"), "true");

  await click(findButton(host, "End link"));
  await flush();
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "unshare" });

  // Already Private: tapping Private is a safe no-op
  const before = changeCalls.length;
  await click(findButton(host, "Private"));
  await flush();
  assert.equal(changeCalls.length, before);

  // Public + saved guests -> tapping Private asks FIRST (Cancel does nothing), then unshares FIRST before clearing guests
  const publicWithGuests = await openDetail(t, {
    cloudflare: true,
    local_locked: false,
    shared: "https://woodshop.example.test/s/abc123",
    guests: 2,
    shares: ["sam@example.com", "pat@example.com"],
  });
  await click(findButton(publicWithGuests, "Private"));
  await flush();
  assert.equal(changeCalls.length, 0, "no mutation before confirmation");
  dialog = findConfirmDialog();
  assert.match(dialog.textContent, /Remove sam@example\.com, pat@example\.com so only you can open woodshop\?/);
  await click(findButton(dialog, "Cancel"));
  await flush();
  assert.equal(changeCalls.length, 0, "Cancel leaves Public + guests untouched");

  await click(findButton(publicWithGuests, "Private"));
  await flush();
  await click(findButton(findConfirmDialog(), "Remove guests"));
  await flush();
  assert.deepEqual(changeCalls, [
    { name: "woodshop", change: "unshare" },
    { name: "woodshop", change: "clear_shares" },
  ]);
  assert.equal(currentApps[0].guests, 0);
  assert.equal(currentApps[0].shared, undefined);

  // Negative test on Public -> Private: if clear_shares fails after unshare, public link is ALREADY closed (fails closed to Shared · 2)
  let callNum = 0;
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    if (String(url) === "/api/apps/change") {
      callNum += 1;
      if (callNum === 2) nextError = { status: 500, error: "could not clear guest list" };
    }
    return origFetch(url, init);
  };
  try {
    const publicClearFail = await openDetail(t, {
      cloudflare: true,
      local_locked: false,
      shared: "https://woodshop.example.test/s/abc123",
      guests: 2,
      shares: ["sam@example.com", "pat@example.com"],
    });
    callNum = 0;
    await click(findButton(publicClearFail, "Private"));
    await flush();
    await click(findButton(findConfirmDialog(), "Remove guests"));
    await flush();
    assert.deepEqual(changeCalls, [
      { name: "woodshop", change: "unshare" },
      { name: "woodshop", change: "clear_shares" },
    ]);
    assert.equal(currentApps[0].shared, undefined, "public link closed even when guest clear fails");
    assert.equal(findButton(publicClearFail, "Public")?.getAttribute("aria-pressed"), "false");
    assert.equal(findButton(publicClearFail, "Shared · 2")?.getAttribute("aria-pressed"), "true");
    assert.match(publicClearFail.textContent, /could not clear guest list/);
  } finally {
    globalThis.fetch = origFetch;
  }

  // Public -> Shared checks readiness BEFORE unsharing (both unready named tunnel and quick tunnel with no tunnel_domain)
  const publicUnready = await openDetail(t, {
    cloudflare: true,
    local_locked: false,
    access_ready: false,
    shared: "https://woodshop.example.test/s/abc123",
    guests: 0,
    shares: [],
  });
  await click(findButton(publicUnready, "Shared"));
  await flush();
  assert.equal(changeCalls.length, 0, "does NOT call unshare when access_ready is false");
  assert.equal(findButton(publicUnready, "Public")?.getAttribute("aria-pressed"), "true");
  assert.match(publicUnready.textContent, /finish my app sign-in setup/);

  const publicQuickTunnel = await openDetail(t, {
    tunnel_domain: "",
    cloudflare: false,
    local_locked: false,
    access_ready: false,
    shared: "https://random.trycloudflare.com",
    guests: 0,
    shares: [],
  });
  await click(findButton(publicQuickTunnel, "Shared"));
  await flush();
  assert.equal(changeCalls.length, 0, "does NOT call unshare when tunnel_domain is empty");
  assert.equal(findButton(publicQuickTunnel, "Public")?.getAttribute("aria-pressed"), "true");
  assert.match(publicQuickTunnel.textContent, /Ask a wolt: set up phone access for my lodge\./);

  // Local only -> Public with saved guests warns naming them (since Cloudflare goes back on)
  const localWithGuests = await openDetail(t, {
    cloudflare: false,
    tailnet: false,
    local_locked: true,
    shared: undefined,
    running: true,
    guests: 2,
    shares: ["a@example.com", "b@example.com"],
  });
  await click(findButton(localWithGuests, "Public"));
  await flush();
  dialog = findConfirmDialog();
  assert.ok(dialog);
  assert.match(
    dialog.textContent,
    /Turning Cloudflare back on also lets 2 saved guests \(a@example\.com, b@example\.com\) back in, even after public access ends\./,
  );
  await click(findButton(dialog, "Cancel"));
  await flush();
  assert.equal(changeCalls.length, 0);
  await click(findButton(localWithGuests, "Public"));
  await flush();
  await click(findButton(findConfirmDialog(), "Make public"));
  await flush();
  assert.deepEqual(changeCalls, [
    { name: "woodshop", change: "cloudflare_on" },
    { name: "woodshop", change: "share" },
  ]);
});

test("Local only partial failure refreshes tags to the real remaining state instead of falsely showing Local only", async (t) => {
  const host = await openDetail(t, { cloudflare: true, tailnet: true, local_locked: false });
  assert.equal(findButton(host, "Cloudflare")?.getAttribute("aria-pressed"), "true");
  assert.equal(findButton(host, "Tailscale")?.getAttribute("aria-pressed"), "true");
  assert.equal(findButton(host, "Local only")?.getAttribute("aria-pressed"), "false");

  // Simulate cloudflare turning off while tailnet refuses (409 with refreshed partial app row)
  nextError = {
    status: 409,
    error: "tailscale still closing",
    app: { ...currentApps[0], cloudflare: false, tailnet: true, local_locked: false },
  };
  await click(findButton(host, "Local only"));
  await flush();
  assert.deepEqual(changeCalls, [{ name: "woodshop", change: "local" }]);
  assert.equal(findButton(host, "Cloudflare")?.getAttribute("aria-pressed"), "false");
  assert.equal(findButton(host, "Tailscale")?.getAttribute("aria-pressed"), "true");
  assert.equal(findButton(host, "Local only")?.getAttribute("aria-pressed"), "false");
  assert.match(host.textContent, /tailscale still closing/);
});

test("inviting and revoking guests works via Shared tag, and unready Cloudflare links route safely via /app/<name>/", async (t) => {
  const host = await openDetail(t, {
    cloudflare: true,
    local_locked: false,
    access_status: "ok",
    access_ready: true,
    shares: [],
    guests: 0,
  });

  await click(findButton(host, "Shared"));
  await flush();
  const input = host.querySelector('input[aria-label="Invite email or @domain"]');
  assert.ok(input, "invite input opened on tapping Shared");
  await setInputValue(input, "Sam@Example.com");
  await click(findButton(host, "Invite"));
  await flush();

  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "invite", entry: "Sam@Example.com" });
  assert.ok(findButton(host, "Shared · 1"));
  assert.equal(findButton(host, "Shared · 1")?.getAttribute("aria-pressed"), "true");

  await click(findButton(host, "Sync"));
  await flush();
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "sync_shares" });

  nextWarning = "closed in the lodge, entry left at Cloudflare";
  await click(host.querySelector('[aria-label="Remove sam@example.com"]'));
  await flush();
  assert.deepEqual(changeCalls.at(-1), { name: "woodshop", change: "revoke", entry: "sam@example.com" });
  assert.match(host.textContent, /closed in the lodge, entry left at Cloudflare/);

  const unreadyHost = await openDetail(t, {
    cloudflare: true,
    local_locked: false,
    access_ready: false,
    url: "https://lodge.example.test/app/woodshop/",
    app_url: "https://woodshop.example.test",
  });
  const addrLink = [...unreadyHost.querySelectorAll("a")].find(
    (a) => a.textContent === "https://woodshop.example.test",
  );
  assert.ok(addrLink);
  assert.equal(addrLink.getAttribute("href"), "https://lodge.example.test/app/woodshop/");
});

test("amber readiness tags show No address yet / 1 step left with dashed border, zero prose until tapped, and one sentence on tap", async (t) => {
  // Missing DNS (dns_ok === false) -> "No address yet" on card and detail header; tap reveals 1 sentence
  const noDnsSheet = await mountSheet(t, { cloudflare: true, access_status: "ok", access_ready: true, dns_ok: false });
  assert.match(noDnsSheet.textContent, /No address yet/);
  assert.doesNotMatch(noDnsSheet.textContent, /ask a wolt to set up app web addresses/);

  const noDnsDetail = await openDetail(t, { cloudflare: true, access_status: "ok", access_ready: true, dns_ok: false });
  const issueBtn = findButton(noDnsDetail, "No address yet");
  assert.ok(issueBtn);
  assert.equal(issueBtn.getAttribute("aria-expanded"), "false");
  assert.match(issueBtn.className, /border-dashed/);
  await click(issueBtn);
  await flush();
  assert.equal(issueBtn.getAttribute("aria-expanded"), "true");
  assert.match(noDnsDetail.textContent, /This app has no Cloudflare web address yet/);

  // dns_ok null or undefined -> NO address warning when access_ready is true
  for (const dnsVal of [null, undefined, true]) {
    const okHost = await mountSheet(t, { cloudflare: true, access_status: "ok", access_ready: true, dns_ok: dnsVal });
    assert.doesNotMatch(okHost.textContent, /No address yet|1 step/);
    assert.match(okHost.textContent, /Private/);
    assert.match(okHost.textContent, /Cloudflare/);
  }

  // Sign-in states: collapsed by default, 1 plain sentence on tap
  for (const [overrides, tagLabel, fixPattern] of [
    [{ access_status: "unset", access_ready: false }, "1 step left", /finish my app sign-in setup/],
    [{ access_status: "pending", access_ready: false }, "Confirm sign-in", /within 10 minutes/],
    [{ access_status: "expired", access_ready: false }, "1 step left", /wasn't confirmed in time/],
    [{ access_status: "invalid", access_ready: false }, "Sign-in damaged", /sign-in setting is damaged/],
    [{ access_status: "ok", access_ready: false }, "1 step left", /finish my app sign-in setup/],
  ]) {
    const host = await mountSheet(t, { cloudflare: true, ...overrides });
    const toggle = findButton(host, tagLabel);
    assert.ok(toggle, `expected collapsed tag ${tagLabel}`);
    assert.doesNotMatch(host.textContent, fixPattern, "no prose paragraph before tap");
    await click(toggle);
    await flush();
    assert.match(host.textContent, fixPattern, "one-sentence fix opens on tap");
  }

  const localHost = await mountSheet(t, { tunnel_domain: "", access_status: "unset", access_ready: false });
  assert.match(localHost.textContent, /Local only/);
  const localDetail = await openDetail(t, { tunnel_domain: "", cloudflare: false, access_status: "unset" });
  await click(findButton(localDetail, "Private"));
  await flush();
  assert.equal(changeCalls.length, 0);
  assert.match(localDetail.textContent, /Ask a wolt: set up phone access for my lodge\./);
});

test("classic /a/<app> (app-page.js) enforces clear-before-unlock negative guard, partial Local only refresh, and No address yet tag", async (t) => {
  const scriptSrc = readFileSync(new URL("../../public/static/app-page.js", import.meta.url), "utf8");
  const appState = {
    name: "woodshop",
    emoji: "🪵",
    description: "Lumber planner",
    keeper: "birch",
    running: true,
    url: "/app/woodshop/",
    app_url: "https://woodshop.example.test",
    tunnel_domain: "example.test",
    access_status: "ok",
    access_ready: true,
    dns_ok: false,
    sharing_enabled: true,
    configured_port: 4006,
    cloudflare: false,
    cloudflare_on: false,
    tailnet_on: false,
    sharing: false,
    guests: 1,
    shares: ["a@example.com"],
  };
  const calls = [];
  let failShares = true;
  let failTailnet = false;

  const pageDom = new JSDOM(
    '<!doctype html><html><body><div id="app-page" data-app-name="woodshop"></div></body></html>',
    {
      url: "https://lodge.example/a/woodshop",
      runScripts: "outside-only",
    },
  );
  const confirms = [];
  pageDom.window.confirm = (msg) => {
    confirms.push(String(msg));
    return true;
  };
  pageDom.window.fetch = async (url, init) => {
    const u = String(url);
    const method = init?.method || "GET";
    if (method === "GET" && u === "/apps/woodshop") {
      return { ok: true, status: 200, json: async () => ({ ...appState, shares: [...appState.shares] }) };
    }
    if (method === "GET" && u === "/wolts") {
      return { ok: true, status: 200, json: async () => [] };
    }
    const body = init?.body ? JSON.parse(init.body) : null;
    calls.push([method, u, body]);
    if (u.endsWith("/shares") && failShares) {
      return { ok: false, status: 500, json: async () => ({ error: "shares clear failed" }) };
    }
    if (u.endsWith("/shares") && Array.isArray(body?.shares)) {
      appState.shares = [];
      appState.guests = 0;
    }
    if (u.endsWith("/cloudflare")) {
      appState.cloudflare = body.on;
      appState.cloudflare_on = body.on;
    }
    if (u.endsWith("/tailnet")) {
      if (failTailnet) return { ok: false, status: 409, json: async () => ({ error: "tailscale busy" }) };
      appState.tailnet_on = body.on;
    }
    if (u.endsWith("/unshare")) {
      appState.sharing = false;
      appState.tunnel_url = null;
    }
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };

  pageDom.window.eval(scriptSrc);
  await new Promise((r) => setTimeout(r, 30));
  t.after(() => pageDom.window.close());

  const root = pageDom.window.document.getElementById("app-page");
  const btn = (label) =>
    [...root.querySelectorAll("button")].find(
      (b) => b.querySelector("span")?.textContent === label || b.textContent === label,
    );

  // 0. Local only -> Public with saved guests names them in confirm() before any API call
  pageDom.window.confirm = (msg) => {
    confirms.push(String(msg));
    return false;
  };
  btn("Public").click();
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(calls.length, 0);
  assert.match(
    confirms.at(-1),
    /Turning Cloudflare back on also lets 1 saved guest \(a@example\.com\) back in, even after public access ends\./,
  );
  pageDom.window.confirm = (msg) => {
    confirms.push(String(msg));
    return true;
  };

  // 1. Negative test: Private from Local only fails guest removal -> /cloudflare is NEVER called
  btn("Private").click();
  await new Promise((r) => setTimeout(r, 30));
  assert.deepEqual(calls, [["PUT", "/apps/woodshop/shares", { shares: [] }]]);
  assert.equal(appState.cloudflare_on, false, "app stays locked on /a/<app> when guest clear fails");
  assert.equal(btn("Local only").getAttribute("aria-pressed"), "true");
  assert.match(root.textContent, /shares clear failed/);

  // 2. Succeeds when guest clear works, and dns_ok=false renders "No address yet" tag (collapsed until tapped)
  calls.length = 0;
  failShares = false;
  btn("Private").click();
  await new Promise((r) => setTimeout(r, 30));
  assert.deepEqual(calls, [
    ["PUT", "/apps/woodshop/shares", { shares: [] }],
    ["POST", "/apps/woodshop/cloudflare", { on: true }],
  ]);
  assert.match(root.textContent, /No address yet/);
  assert.doesNotMatch(root.textContent, /This app has no Cloudflare web address yet/);
  btn("No address yet").click();
  await new Promise((r) => setTimeout(r, 20));
  assert.match(root.textContent, /This app has no Cloudflare web address yet/);

  // 3. Partial Local only failure: cloudflare turns off, tailnet refuses -> tags show Tailscale on, NOT Local only
  appState.tailnet_on = true;
  failTailnet = true;
  calls.length = 0;
  btn("Local only").click();
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(calls.length, 2, "both cloudflare and tailnet switches attempted");
  assert.equal(btn("Cloudflare").getAttribute("aria-pressed"), "false");
  assert.equal(btn("Tailscale").getAttribute("aria-pressed"), "true");
  assert.equal(btn("Local only").getAttribute("aria-pressed"), "false");
  assert.match(root.textContent, /tailscale busy/);

  // 4. Public -> Shared on /a/<app> when !access_ready does NOT call /unshare and reveals readiness fix
  appState.cloudflare_on = true;
  appState.sharing = true;
  appState.tunnel_url = "https://woodshop.example.test";
  appState.access_ready = false;
  appState.dns_ok = true;
  appState.shares = ["a@example.com"];
  appState.guests = 1;
  calls.length = 0;
  btn("Tailscale").click(); // trigger reload of updated appState (turns off tailscale cleanly once failTailnet=false)
  failTailnet = false;
  calls.length = 0;
  btn("Tailscale").click();
  await new Promise((r) => setTimeout(r, 25));
  calls.length = 0;

  btn("Shared · 1").click();
  await new Promise((r) => setTimeout(r, 25));
  assert.equal(calls.length, 0, "/a/<app> does not unshare when !access_ready");
  assert.equal(btn("Public").getAttribute("aria-pressed"), "true");
  assert.match(root.textContent, /finish my app sign-in setup/);

  // 5. Public -> Private on /a/<app> with saved guests calls /unshare FIRST, so failed guest clear still closes Public
  failShares = true;
  calls.length = 0;
  btn("Private").click();
  await new Promise((r) => setTimeout(r, 30));
  assert.deepEqual(calls, [
    ["POST", "/apps/woodshop/unshare", null],
    ["PUT", "/apps/woodshop/shares", { shares: [] }],
  ]);
  assert.equal(appState.sharing, false, "/a/<app> closed public link before attempting guest clear");
  assert.equal(btn("Public").getAttribute("aria-pressed"), "false");
  assert.equal(btn("Shared · 1").getAttribute("aria-pressed"), "true");
  assert.match(root.textContent, /shares clear failed/);
});
