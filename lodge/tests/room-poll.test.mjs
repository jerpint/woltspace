// The room's poll (src/room.ts) with the page in sight and out of it.
import assert from "node:assert/strict";
import test from "node:test";
import { createServer } from "vite";
import { page } from "./visibility.mjs";

const { hide, show, slip } = page();
const { default: React, act } = await import("react");
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { useRoom } = await vite.ssrLoadModule("/src/room.ts");
await vite.close();

const STATE = { title: "lodge", me: "a@b", lodge: true, version: "1", members: { people: [], wolts: [] }, working: {} };

function Screen({ room }) {
  room.now = useRoom();
  room.draws++;
  room.states.add(room.now.state);
  return null;
}

// a room that answers at once with what `room.state` and `room.messages` say, and a screen that counts its draws
async function open(t, messages = []) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval", "Date"], now: 1_700_000_000_000 });
  localStorage.clear();
  const room = { state: STATE, messages, asked: [], states: new Set(), draws: 0, saves: 0, now: null };
  const real = Storage.prototype.setItem;
  t.mock.method(Storage.prototype, "setItem", function (...a) {
    room.saves++;
    return real.apply(this, a);
  });
  globalThis.fetch = async (url) => {
    room.asked.push(String(url));
    if (room.down) throw new Error("no network");
    const after = Number(new URL(url, "https://lodge.example").searchParams.get("after"));
    return new Response(
      JSON.stringify({
        ...room.state,
        reactions: {},
        rx: 0,
        messages: room.messages.filter((m) => m.n > after).slice(0, 500),
      }),
    );
  };
  const root = createRoot(document.createElement("div"));
  await act(async () => root.render(React.createElement(Screen, { room })));
  room.close = async () => {
    await act(async () => root.unmount());
    show(true);
    t.mock.timers.reset();
    t.mock.restoreAll();
  };
  t.after(room.close);
  room.pass = async (ms) => {
    for (let at = 0; at < ms; at += 500)
      await act(async () => {
        t.mock.timers.tick(500);
        for (let i = 0; i < 20; i++) await Promise.resolve();
        await new Promise((r) => setImmediate(r));
      });
  };
  await room.pass(1000);
  return room;
}

test("in sight, the room is asked every 2 s", async (t) => {
  const room = await open(t);
  const n = room.asked.length;
  await room.pass(20_000);
  assert.equal(room.asked.length - n, 10);
});

test("hidden, the room is not asked at all; back on screen it is asked at once and shows what came meanwhile", async (t) => {
  const room = await open(t);
  hide();
  const n = room.asked.length;
  await room.pass(120_000);
  assert.equal(room.asked.length, n);
  room.messages = [{ n: 1, id: "m1", at: 1, kind: "wolt", wolt: "rocky", text: "done" }];
  await act(async () => {
    show(true);
    await new Promise((r) => setImmediate(r));
  });
  assert.equal(room.asked.length, n + 1); // no time has passed
  await room.pass(500);
  assert.deepEqual(
    room.now.msgs.map((m) => m.text),
    ["done"],
  );
  await room.pass(10_000);
  assert.ok(room.asked.length >= n + 5, "and it goes on every 2 s");
});

test("an answer on its way when the page is hidden starts no next poll", async (t) => {
  const room = await open(t);
  let answer;
  const was = globalThis.fetch;
  globalThis.fetch = async (url) => {
    await new Promise((r) => {
      answer = r;
    });
    return was(url);
  };
  await room.pass(2000);
  hide();
  globalThis.fetch = was;
  const n = room.asked.length;
  answer();
  await room.pass(30_000);
  assert.equal(room.asked.length, n + 1);
});

test("a room that can't be reached is not retried while hidden, and is on return", async (t) => {
  const room = await open(t);
  room.down = true;
  await room.pass(4000);
  hide();
  const n = room.asked.length;
  dispatchEvent(new Event("online"));
  await room.pass(30_000);
  assert.equal(room.asked.length, n);
  room.down = false;
  show(true);
  await room.pass(500);
  assert.equal(room.now.error, "");
  assert.equal(room.now.link, "live");
});

test("the event that said the page was hidden never came: the poll stops, and still starts again on return", async (t) => {
  const focus = () => {
    slip(true);
    dispatchEvent(new Event("focus"));
  };
  for (const back of [() => show(true), focus]) {
    const room = await open(t);
    slip(false);
    await room.pass(10_000);
    const n = room.asked.length;
    await room.pass(30_000);
    assert.equal(room.asked.length, n, "stopped");
    await act(async () => back());
    assert.equal(room.asked.length, n + 1, "asked at once");
    await room.pass(20_000);
    assert.ok(room.asked.length >= n + 10 && room.asked.length <= n + 12, `one loop: ${room.asked.length - n} polls`);
    await room.close();
  }
});

test("something done from this page still asks the room, hidden or not", async (t) => {
  const room = await open(t);
  hide();
  const n = room.asked.length;
  dispatchEvent(new Event("room:refresh"));
  await room.pass(10_000);
  assert.equal(room.asked.length, n + 1);
});

test("an answer that says nothing new draws nothing and saves nothing", async (t) => {
  const room = await open(t);
  await room.pass(2000);
  const { draws, saves } = room,
    states = room.states.size,
    n = room.asked.length;
  await room.pass(20_000);
  assert.equal(room.asked.length - n, 10);
  assert.deepEqual([room.draws, room.saves, room.states.size], [draws, saves, states]);
  // "5m ago" is worked out when a line is drawn: a quiet page is still drawn twice a minute, and still saves nothing
  await room.pass(100_000);
  // (React may run the component once more after each before it settles)
  assert.ok(room.draws - draws >= 3 && room.draws - draws <= 8, `${room.draws - draws} draws in two minutes`);
  assert.deepEqual([room.saves, room.states.size], [saves, states]);
});

test("a room that says the same reactions in every answer says nothing new; another one, or one taken back, is", async (t) => {
  const room = await open(t);
  const thumb = { who: "p:a@b", emoji: "👍" };
  let reactions = { m1: [thumb], m2: [] };
  const was = globalThis.fetch;
  globalThis.fetch = async (url) => new Response(JSON.stringify({ ...(await (await was(url)).json()), reactions }));
  await room.pass(4000);
  assert.deepEqual(room.now.state.reactions, { m1: [thumb] });
  const { saves } = room,
    states = room.states.size;
  await room.pass(20_000);
  assert.deepEqual([room.saves, room.states.size], [saves, states]);
  reactions = { m1: [thumb, { who: "w:rocky", emoji: "🐚" }] };
  await room.pass(2000);
  assert.equal(room.now.state.reactions.m1.length, 2);
  reactions = { m1: [] };
  await room.pass(2000);
  assert.equal(room.now.state.reactions.m1, undefined);
});

test("a change in the state, a message and a reaction each show at the next answer and are saved", async (t) => {
  const room = await open(t);
  const { saves } = room;
  room.state = { ...STATE, working: { rocky: true } };
  await room.pass(2000);
  assert.deepEqual(room.now.state.working, { rocky: true });
  await room.pass(1000);
  assert.equal(room.saves, saves + 1);
  room.messages = [{ n: 1, id: "m1", at: 1, kind: "wolt", wolt: "rocky", text: "hi" }];
  await room.pass(2000);
  assert.equal(room.now.msgs.length, 1);
  await room.pass(1000);
  assert.equal(room.saves, saves + 2);
  const was = globalThis.fetch;
  globalThis.fetch = async (url) => {
    const s = await (await was(url)).json();
    globalThis.fetch = was;
    return new Response(JSON.stringify({ ...s, reactions: { m1: [{ who: "p:a@b", emoji: "🐚" }] }, rx: 1 }));
  };
  await room.pass(4000);
  assert.equal(room.now.state.reactions.m1[0].emoji, "🐚", "and it stays when the next answer has no reactions");
});

test("after the last page of a long history nothing more is waiting, also when the answer changed nothing else", async (t) => {
  const messages = Array.from({ length: 501 }, (_, i) => ({
    n: i + 1,
    id: `m${i + 1}`,
    at: 1,
    kind: "wolt",
    wolt: "rocky",
    text: "hi",
  }));
  const room = await open(t, messages);
  await room.pass(4000);
  assert.equal(room.now.msgs.length, 501);
  assert.equal(room.now.state.more, false);
});
