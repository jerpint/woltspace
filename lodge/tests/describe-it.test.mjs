// DescribeIt.tsx: once the colours window is closed, or another wolt picked, an earlier ask no longer polls or paints.
import assert from "node:assert/strict";
import { after, test } from "node:test";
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
  "HTMLTextAreaElement",
  "Node",
  "Event",
])
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// every call waits until the test answers it, so a close can land while it is in flight
let calls = [];
globalThis.fetch = (url, init) =>
  new Promise((answer) => calls.push({ url: String(url), method: init?.method ?? "GET", answer }));

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "silent" });
after(() => vite.close());
const { createRoot } = await import("react-dom/client");
const { DescribeIt } = await vite.ssrLoadModule("/src/DescribeIt.tsx");

const settle = () => act(() => new Promise((r) => setImmediate(r)));
const reply = async (body) => {
  const call = calls.shift();
  call.answer(new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } }));
  await settle();
  return call;
};
const click = async (label) => {
  const button = [...document.querySelectorAll("button")].find((b) => b.textContent.startsWith(label));
  await act(async () => button.click());
};

// a window with words typed and "ask pip" tapped, its first call still unanswered
async function asked(t) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  calls = [];
  const painted = [];
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const wolts = [{ wolt: "pip" }, { wolt: "bo" }];
  await act(async () =>
    root.render(React.createElement(DescribeIt, { wolts, main: "pip", onColours: (v) => painted.push(v) })),
  );
  await reply({ vars: {} });
  const box = host.querySelector("textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(dom.window.HTMLTextAreaElement.prototype, "value").set.call(box, "dusk");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click("ask pip");
  const close = async () => {
    await act(async () => root.unmount());
    host.remove();
  };
  const tick = async () => {
    await act(async () => t.mock.timers.tick(3000));
    await settle();
  };
  return { painted, close, tick };
}
const NEW = { vars: { "--color-acc": "#1f6f8b" } };

test("left open, what the wolt wrote is tried once it reads the same twice", async (t) => {
  const { painted, close, tick } = await asked(t);
  await reply({ vars: {} });
  await reply({ ok: true });
  await tick();
  await reply(NEW);
  await tick();
  await reply(NEW);
  assert.deepEqual(painted, [NEW.vars]);
  await close();
});

for (const [when, before] of [
  ["while looking at what is there", []],
  ["while sending", [{ vars: {} }]],
])
  test(`closed ${when}: the ask never starts polling`, async (t) => {
    const { painted, close, tick } = await asked(t);
    for (const body of before) await reply(body);
    await close();
    while (calls.length) await reply(calls[0].method === "POST" ? { ok: true } : { vars: {} });
    await tick();
    assert.equal(calls.length, 0);
    assert.deepEqual(painted, []);
  });

test("closed during a poll: nothing is painted and the polling ends", async (t) => {
  const { painted, close, tick } = await asked(t);
  await reply({ vars: {} });
  await reply({ ok: true });
  await tick();
  await reply(NEW);
  await tick(); // the second, matching read is in flight
  await close();
  await reply(NEW);
  await tick();
  assert.equal(calls.length, 0);
  assert.deepEqual(painted, []);
});

test("another wolt picked while the first is polled: the first paints nothing", async (t) => {
  const { painted, close, tick } = await asked(t);
  await reply({ vars: {} });
  await reply({ ok: true });
  await tick();
  await reply(NEW);
  await tick();
  await click("bo");
  while (calls.length) await reply(calls[0].url.includes("pip") ? NEW : { vars: {} });
  await tick();
  assert.equal(calls.length, 0);
  assert.deepEqual(painted, []);
  await close();
});
