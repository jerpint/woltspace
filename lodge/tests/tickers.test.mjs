// What ticks by itself on the page, and that it stops while nobody is looking: the lore under a busy wolt, and a group's seats.
import assert from "node:assert/strict";
import test from "node:test";
import { createServer } from "vite";
import { page } from "./visibility.mjs";

const { hide, show, slip } = page();
const { default: React, act } = await import("react");
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const load = (f) => vite.ssrLoadModule(`/src/${f}`);
const { WorkingLore } = await load("WorkingLore.tsx");
const { WoltStrip } = await load("WoltStrip.tsx");
const { Sidebar } = await load("Sidebar.tsx");
const { Profile } = await load("Profile.tsx");
const { GroupSeatsBar } = await load("GroupSeatsBar.tsx");
const { Covered } = await load("useTick.ts");
await vite.close();
const h = React.createElement;

const wolt = { wolt: "rocky", owner: "a@b", creature: "raccoon" };
const busy = {
  title: "x",
  me: "a@b",
  members: { people: [{ email: "a@b", name: "a", color: "#111" }], wolts: [wolt] },
  working: { rocky: true },
  seen: {},
  tabs: [],
};
const idle = { ...busy, working: {} };
const person = () => ({ name: "a", color: "#111" });
const none = () => {};
const sidebar = (state) =>
  h(Sidebar, {
    onInvite: none,
    state,
    ctx: { person, wolts: [wolt], busy: () => [] },
    roots: [],
    replies: new Map(),
    seen: {},
    current: "",
    title: "x",
    menu: false,
    onMenu: none,
    onOpen: none,
    onNew: none,
    onPick: none,
    onAgent: none,
  });
const profile = (state) =>
  h(Profile, { who: "w:rocky", state, person, msgs: [], onOpen: none, onPick: none, onClose: none });
const strip = (state) => h(WoltStrip, { state, person, open: true });

async function mount(t, element) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const live = new Map(); // running intervals by period
  const set = globalThis.setInterval,
    clear = globalThis.clearInterval;
  globalThis.setInterval = (f, ms) => {
    const id = set(f, ms);
    live.set(id, ms);
    return id;
  };
  globalThis.clearInterval = (id) => {
    live.delete(id);
    clear(id);
  };
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    assert.equal(live.size, 0, "nothing left running");
    globalThis.setInterval = set;
    globalThis.clearInterval = clear;
    host.remove();
    show(true);
  });
  return {
    running: (ms) => [...live.values()].filter((x) => x === ms).length,
    pass: (ms) => act(async () => t.mock.timers.tick(ms)),
    lore: () => document.querySelector(".lore.new")?.textContent,
    render: (e) => act(async () => root.render(e)),
  };
}

for (const [name, element] of [
  ["WorkingLore", h(WorkingLore, { wolt: "rocky", creature: "raccoon" })],
  ["WoltStrip", strip(busy)],
  ["Sidebar", sidebar(busy)],
  ["Profile", profile(busy)],
])
  test(`${name}: a busy wolt's lore moves on in sight, has no timer while hidden, and goes on afterwards`, async (t) => {
    const p = await mount(t, element);
    assert.equal(p.running(2400), 1);
    const first = p.lore();
    await p.pass(2400);
    const second = p.lore();
    assert.notEqual(second, first);
    await act(async () => hide());
    assert.equal(p.running(2400), 0);
    await p.pass(60_000);
    assert.equal(p.lore(), second);
    await act(async () => show(true));
    assert.equal(p.running(2400), 1);
    await p.pass(2400);
    assert.notEqual(p.lore(), second);
  });

for (const [name, element] of [
  ["WorkingLore, out of reach", h(WorkingLore, { wolt: "rocky", away: true })],
  ["WoltStrip", strip(idle)],
  ["Sidebar", sidebar(idle)],
  ["Profile", profile(idle)],
])
  test(`${name}: nobody busy, no timer`, async (t) => {
    const p = await mount(t, element);
    assert.equal(p.running(2400), 0);
  });

test("the list under an open chat doesn't tick, and does again when the chat is gone", async (t) => {
  const under = (on) => h(Covered.Provider, { value: on }, strip(busy));
  const p = await mount(t, under(true));
  assert.equal(p.running(2400), 0);
  await p.render(under(false));
  assert.equal(p.running(2400), 1);
});

test("the event that said the page was hidden never came: the lore stops, and goes on when the page is back", async (t) => {
  const p = await mount(t, h(WorkingLore, { wolt: "rocky", creature: "raccoon" }));
  const first = p.lore();
  slip(false);
  await p.pass(10_000);
  assert.equal(p.lore(), first);
  assert.equal(p.running(2400), 0);
  await act(async () => show(true));
  assert.equal(p.running(2400), 1);
  await p.pass(2400);
  assert.notEqual(p.lore(), first);
});

test("a group's seats are asked for every 10 s in sight, not while hidden, and at once on return", async (t) => {
  let asked = 0;
  globalThis.fetch = async () => {
    asked++;
    return new Response(JSON.stringify({ sessions: [] }));
  };
  const state = { ...idle, groups: { g: { gid: "g", lead: "rocky", members: ["rocky"], closed: false } } };
  const p = await mount(t, h(GroupSeatsBar, { thread: "g", state }));
  assert.equal(asked, 1);
  await p.pass(20_000);
  assert.equal(asked, 3);
  await act(async () => hide());
  await p.pass(60_000);
  assert.equal(asked, 3);
  assert.equal(p.running(10_000), 0);
  await act(async () => show(true));
  assert.equal(asked, 4);
  await p.pass(10_000);
  assert.equal(asked, 5);
});
