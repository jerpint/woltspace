// The update offer at the foot of the chat list (src/UpdateOffer.tsx), in a disposable DOM.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
for (const key of [
  "window",
  "document",
  "navigator",
  "location",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "localStorage",
])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
// the sheet asks how wide the screen is, and the motion library whether to move less
dom.window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {} });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { UpdateOffer } = await vite.ssrLoadModule("/src/UpdateOffer.tsx");
await vite.close();

const asked = [];
let answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
globalThis.fetch = async (url, init) => {
  asked.push([url, JSON.parse(init.body)]);
  return answer();
};

async function mount(t, update) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(UpdateOffer, { update })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
    localStorage.clear();
  });
  host.again = (props) => act(async () => root.render(React.createElement(UpdateOffer, { update, ...props })));
  return host;
}
const click = (el) => act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
const named = (host, text) => [...host.querySelectorAll("button")].find((b) => b.textContent.trim() === text);
const NOTES = "https://github.com/jerpint/woltspace/releases/tag/v0.6.9";

test("with no newer release nothing is drawn", async (t) => {
  const host = await mount(t, undefined);
  assert.equal(host.innerHTML, "");
});

test("a release on the installed line: one tap opens it, the second installs exactly that release", async (t) => {
  asked.length = 0;
  const host = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true });
  const pill = host.querySelector("button[aria-haspopup]");
  assert.equal(pill.querySelector("[data-title]").textContent, "Update available");
  assert.equal(host.querySelector('[role="dialog"]'), null);
  assert.equal(named(host, "Update now"), undefined, "the first tap installs nothing");
  await click(pill);
  assert.equal(host.querySelector('[role="dialog"]').getAttribute("aria-label"), "Software update");
  assert.match(host.textContent, /Woltspace 0\.6\.9You have 0\.6\.8/);
  assert.equal(host.querySelector("a").href, NOTES);
  assert.deepEqual(asked, []);
  await click(named(host, "Update now"));
  assert.deepEqual(asked, [["/api/update", { version: "0.6.9" }]]);
  assert.match(host.textContent, /Updating…/);
  assert.match(host.textContent, /it reloads by itself/);
  assert.equal(named(host, "Update now"), undefined, "no second install while one runs");
  const bar = () => Number(host.querySelector('[role="progressbar"]').getAttribute("aria-valuenow"));
  assert.ok(bar() > 0 && bar() < 100, "under way");
});

test("100% only when the new release answers, and then the page reloads once", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  let reloads = 0;
  const reload = () => reloads++;
  const host = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true, running: true });
  const bar = () => Number(host.querySelector('[role="progressbar"]').getAttribute("aria-valuenow"));
  // the lodge is back without its offer, still on the old release: not done
  await host.again({ update: undefined, release: "0.6.8", reload });
  assert.ok(bar() < 100);
  await host.again({ update: undefined, release: "0.6.9", reload });
  assert.equal(bar(), 100);
  assert.equal(reloads, 0);
  await act(async () => t.mock.timers.tick(1500));
  assert.equal(reloads, 1);
  assert.equal(localStorage.getItem("woltspace-update"), null);
});

test("a refusal is said, and the button is back", async (t) => {
  answer = () => new Response(JSON.stringify({ error: "the update is already running" }), { status: 409 });
  t.after(() => {
    answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
  });
  const host = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true });
  await click(host.querySelector("button[aria-haspopup]"));
  await click(named(host, "Update now"));
  assert.match(host.textContent, /Last try failed: the update is already running/);
  assert.ok(named(host, "Update now"));
});

test("a newer release line is shown with its notes and no install button", async (t) => {
  const host = await mount(t, { installed: "0.6.8", target: "0.7.0", notes: NOTES, direct: false });
  const pill = host.querySelector("button[aria-haspopup]");
  await click(pill);
  assert.match(host.textContent, /Woltspace 0\.7\.0/);
  assert.match(host.textContent, /new release line/);
  assert.equal(named(host, "Update now"), undefined);
});

test("what the lodge says about a running or failed install is shown", async (t) => {
  const running = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true, running: true });
  assert.equal(running.querySelector("button[aria-haspopup] [data-title]").textContent, "Updating…");
  const failed = await mount(t, {
    installed: "0.6.8",
    target: "0.6.9",
    notes: NOTES,
    direct: true,
    error: "no network",
  });
  await click(failed.querySelector("button[aria-haspopup]"));
  assert.match(failed.textContent, /Last try failed: no network/);
});
