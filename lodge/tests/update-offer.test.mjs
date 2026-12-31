// The update offer at the top of the chat list and in the menu (src/UpdateOffer.tsx), in a disposable DOM.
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
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { UpdateOffer } = await vite.ssrLoadModule("/src/UpdateOffer.tsx");
const { onAskWolt } = await vite.ssrLoadModule("/src/askWolt.ts");
await vite.close();

const asked = [];
let answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
globalThis.fetch = async (url, init) => {
  asked.push([url, JSON.parse(init.body)]);
  return answer();
};

async function mount(t, update, more = {}) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(UpdateOffer, { update, ...more })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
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
  const pill = host.querySelector("button[aria-expanded]");
  assert.equal(pill.textContent.trim(), "Update to 0.6.9");
  assert.equal(pill.getAttribute("aria-expanded"), "false");
  assert.equal(named(host, "Update now"), undefined, "the first tap installs nothing");
  await click(pill);
  assert.match(host.textContent, /0\.6\.8 → 0\.6\.9/);
  assert.equal(host.querySelector("a").href, NOTES);
  assert.deepEqual(asked, []);
  await click(named(host, "Update now"));
  assert.deepEqual(asked, [["/api/update", { version: "0.6.9" }]]);
  assert.match(host.textContent, /Updating…/);
  assert.match(host.textContent, /comes back by itself/);
  assert.equal(named(host, "Update now"), undefined, "no second install while one runs");
});

test("a refusal is said, and the button is back", async (t) => {
  answer = () => new Response(JSON.stringify({ error: "the update is already running" }), { status: 409 });
  t.after(() => {
    answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
  });
  const host = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true });
  await click(host.querySelector("button[aria-expanded]"));
  await click(named(host, "Update now"));
  assert.match(host.textContent, /Last try failed: the update is already running/);
  assert.ok(named(host, "Update now"));
});

test("a newer release line is shown with its notes and no install button", async (t) => {
  const host = await mount(t, { installed: "0.6.8", target: "0.7.0", notes: NOTES, direct: false });
  const pill = host.querySelector("button[aria-expanded]");
  assert.equal(pill.textContent.trim(), "Woltspace 0.7.0 is out");
  await click(pill);
  assert.match(host.textContent, /new release line/);
  assert.equal(named(host, "Update now"), undefined);
});

test("what the lodge says about a running or failed install is shown", async (t) => {
  const running = await mount(t, { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true, running: true });
  assert.equal(running.querySelector("button[aria-expanded]").textContent.trim(), "Updating…");
  const failed = await mount(t, {
    installed: "0.6.8",
    target: "0.6.9",
    notes: NOTES,
    direct: true,
    error: "no network",
  });
  await click(failed.querySelector("button[aria-expanded]"));
  assert.match(failed.textContent, /Last try failed: no network/);
});

test("the one on the chat list is put away for that release only; the menu's has no way to put it away", async (t) => {
  localStorage.clear();
  t.after(() => localStorage.clear());
  const update = { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true };
  const list = await mount(t, update, { dismissible: true });
  await click(list.querySelector('button[aria-label="Not now"]'));
  assert.equal(list.innerHTML, "");
  const again = await mount(t, update, { dismissible: true });
  assert.equal(again.innerHTML, "", "still away after the page is opened again");
  const menu = await mount(t, update);
  assert.equal(menu.querySelector("button[aria-expanded]").textContent.trim(), "Update to 0.6.9");
  assert.equal(menu.querySelector('button[aria-label="Not now"]'), null);
  const next = await mount(t, { ...update, target: "0.6.10" }, { dismissible: true });
  assert.equal(next.querySelector("button[aria-expanded]").textContent.trim(), "Update to 0.6.10");
  const running = await mount(t, { ...update, running: true }, { dismissible: true });
  assert.equal(running.querySelector("button[aria-expanded]").textContent.trim(), "Updating…");
  assert.equal(running.querySelector('button[aria-label="Not now"]'), null);
});

test("an install that fails after it was accepted says why on the same card, and can be tried again", async (t) => {
  asked.length = 0;
  let attempt = 0;
  answer = () => new Response(JSON.stringify({ ok: true, attempt: ++attempt }), { status: 202 });
  t.after(() => {
    answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
  });
  const update = { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const show = (u) => act(async () => root.render(React.createElement(UpdateOffer, { update: u })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  await show(update);
  await click(host.querySelector("button[aria-expanded]"));
  await click(named(host, "Update now"));
  assert.match(host.textContent, /Updating…/);
  await show({ ...update }); // a state from before the tap: still this page's install
  assert.match(host.textContent, /Updating…/);
  await show({ ...update, attempt: 1, running: true });
  assert.match(host.textContent, /Updating…/);
  await show({ ...update, attempt: 1, error: "lodge state is 'degraded'" });
  assert.match(host.textContent, /Last try failed: lodge state is 'degraded'/);
  assert.ok(named(host, "Update now"), "the button is back");
  await click(named(host, "Update now"));
  assert.equal(asked.length, 2);
  assert.match(host.textContent, /Updating…/, "the old failure is not shown over the new try");
  assert.doesNotMatch(host.textContent, /Last try failed/);
  await show({ ...update, attempt: 2, error: "no network" });
  assert.match(host.textContent, /Last try failed: no network/);
});

test("another release than the one the card was about starts closed, with nothing carried over", async (t) => {
  const update = { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const show = (u) => act(async () => root.render(React.createElement(UpdateOffer, { update: u })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  await show({ ...update, attempt: 1, error: "no network" });
  await click(host.querySelector("button[aria-expanded]"));
  assert.match(host.textContent, /Last try failed: no network/);
  await show({ ...update, target: "0.6.10", attempt: 1 });
  const pill = host.querySelector("button[aria-expanded]");
  assert.equal(pill.textContent.trim(), "Update to 0.6.10");
  assert.equal(pill.getAttribute("aria-expanded"), "false");
  assert.equal(named(host, "Update now"), undefined, "the new release needs its own first tap");
});

function card(t) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return { host, show: (u) => act(async () => root.render(React.createElement(UpdateOffer, { update: u }))) };
}

test("a lodge program that started again knows nothing of the install: its state is believed", async (t) => {
  answer = () => new Response(JSON.stringify({ ok: true, attempt: 1, since: 100 }), { status: 202 });
  t.after(() => {
    answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
  });
  const update = { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true, since: 100 };
  const { host, show } = card(t);
  await show(update);
  await click(host.querySelector("button[aria-expanded]"));
  await click(named(host, "Update now"));
  assert.match(host.textContent, /Updating…/);
  await show({ ...update, since: 200 }); // the install rolled back: same release on offer, a new count
  assert.doesNotMatch(host.textContent, /Updating…/);
  assert.ok(named(host, "Update now"), "the button is back");
});

test("an answer that comes back after the offer changed says nothing about the new release", async (t) => {
  let settle;
  answer = () => new Promise((done) => (settle = done));
  t.after(() => {
    answer = () => new Response(JSON.stringify({ ok: true }), { status: 202 });
  });
  const update = { installed: "0.6.8", target: "0.6.9", notes: NOTES, direct: true, since: 100 };
  const { host, show } = card(t);
  await show(update);
  await click(host.querySelector("button[aria-expanded]"));
  await click(named(host, "Update now"));
  assert.match(host.textContent, /Updating…/);
  await show({ ...update, target: "0.6.10" });
  assert.equal(host.querySelector("button[aria-expanded]").textContent.trim(), "Update to 0.6.10");
  await act(async () =>
    settle(new Response(JSON.stringify({ error: "that release is not on offer here" }), { status: 409 })),
  );
  await click(host.querySelector("button[aria-expanded]"));
  assert.doesNotMatch(host.textContent, /Last try failed/);
  assert.doesNotMatch(host.textContent, /Updating…/);
  assert.ok(named(host, "Update now"));
});

test("Ask a wolt hands over a written request, for either kind of release, and installs nothing itself", async (t) => {
  asked.length = 0;
  const requests = [];
  t.after(onAskWolt((request) => requests.push(request)));
  for (const [target, direct] of [
    ["0.6.9", true],
    ["0.7.0", false],
  ]) {
    const host = await mount(t, { installed: "0.6.8", target, notes: NOTES, direct });
    await click(host.querySelector("button[aria-expanded]"));
    await click(named(host, "Ask a wolt"));
    const request = requests.pop();
    assert.ok(request.includes(`from Woltspace 0.6.8 to ${target}`), request);
    assert.ok(request.includes("woltspace-update skill"), request);
    assert.ok(request.includes(NOTES), request);
  }
  assert.deepEqual(asked, [], "the lodge is asked for nothing: the wolt does the update");
});
