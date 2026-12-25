// The page's pipe while nobody is looking: no heartbeat, no reconnecting, and a live connection at once on return.
import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { open } from "../src/pipe.js";
import { b64e, Host } from "../src/seal.js";
import { page } from "./visibility.mjs";

const { hide, show, slip } = page();
const ROOM = Uint8Array.from({ length: 16 }, (_, i) => i + 1),
  SECRET = Uint8Array.from({ length: 32 }, (_, i) => i + 7);
const LINK = `https://relay.example/r/${b64e(ROOM)}#h.${b64e(SECRET)}.the-host-token-0123456789`;

// a relay with one room; `up: false` refuses connections, `mute` lets a socket stand open with nobody behind it
function world() {
  const w = { up: true, sockets: [], pings: 0, asked: [] };
  w.WebSocket = class {
    readyState = 0;
    host = new Host(ROOM, { h: SECRET });
    queue = Promise.resolve();
    constructor() {
      w.sockets.push(this);
      queueMicrotask(() => {
        if (!w.up) return this.gone();
        this.readyState = 1;
        this.onopen?.();
      });
    }
    gone() {
      this.readyState = 3;
      this.onclose?.({ code: 1006 });
    }
    send(text) {
      const frame = JSON.parse(text);
      if (frame.ping) {
        w.pings++;
        return;
      }
      this.queue = this.queue.then(async () => {
        if (this.mute) return;
        if (!this.session) {
          const got = await this.host.hi(frame.data);
          this.session = got[1];
          return this.onmessage?.({ data: JSON.stringify({ data: got[0] }) });
        }
        const req = await this.session.open(frame.data);
        w.asked.push(req.path);
        if (req.path === "/never") return;
        this.onmessage?.({
          data: JSON.stringify({
            data: await this.session.seal({ t: "res", id: req.id, status: 200, body: req.path }),
          }),
        });
      });
    }
    close() {
      if (this.readyState < 2) queueMicrotask(() => this.gone());
    }
  };
  return w;
}
async function start(t, options) {
  const w = world(),
    states = [];
  const pipe = open(LINK, { WebSocket: w.WebSocket, waits: [10], pingEvery: 30, timeout: 3000, ...options });
  pipe.onState((s) => states.push(s));
  t.after(() => {
    pipe.close();
    show(true);
  });
  await pipe.request("GET", "/first");
  return { w, pipe, states };
}

test("in sight it says it is still here; hidden it says nothing", async (t) => {
  const { w } = await start(t);
  await delay(110);
  assert.ok(w.pings >= 2, `${w.pings} pings`);
  hide();
  const n = w.pings;
  await delay(150);
  assert.equal(w.pings, n);
});

test("a short look away keeps the connection, and the heartbeat goes on", async (t) => {
  const { w } = await start(t, { pingEvery: 200 });
  hide();
  await delay(20);
  show(true);
  assert.equal(w.pings, 1); // at once
  await delay(300);
  assert.ok(w.pings >= 2);
  assert.equal(w.sockets.length, 1);
});

test("after a long look away the answer comes over a new connection, though the old one looks open", async (t) => {
  const { w, pipe, states } = await start(t);
  hide();
  await delay(60);
  w.sockets[0].mute = true; // the relay let it go and nobody told the page
  show(true);
  assert.equal((await pipe.request("GET", "/api/state")).body, "/api/state");
  assert.equal(w.sockets.length, 2);
  assert.deepEqual(states, ["open"], "and the page never says offline");
  await delay(20);
  assert.equal(w.sockets[0].readyState, 3);
  await delay(80);
  assert.ok(w.pings >= 1);
});

test("a connection lost while hidden is made again on return, not before", async (t) => {
  const { w, pipe, states } = await start(t);
  hide();
  w.sockets[0].gone();
  await delay(80);
  assert.equal(w.sockets.length, 1);
  show(true);
  assert.equal(w.sockets.length, 2);
  assert.equal((await pipe.request("GET", "/api/state")).status, 200);
  assert.deepEqual(states, ["open"]);
});

test("offline when the page was hidden: no more tries until it is back", async (t) => {
  const { w, pipe } = await start(t);
  w.up = false;
  w.sockets[0].gone();
  await delay(40);
  assert.equal(pipe.state, "offline");
  hide();
  await delay(20);
  const n = w.sockets.length;
  await delay(80);
  assert.equal(w.sockets.length, n);
  w.up = true;
  show(true);
  assert.equal((await pipe.request("GET", "/api/state")).status, 200);
  assert.equal(pipe.state, "open");
});

test("what you sent just before locking the phone still goes out", async (t) => {
  const { w, pipe } = await start(t);
  hide();
  w.sockets[0].gone();
  await delay(20);
  assert.equal((await pipe.request("POST", "/api/messages", { cid: "c1" })).status, 200);
  assert.equal(w.sockets.length, 2);
});

test("a message waiting for a connection when the phone is locked goes out when there is one", async (t) => {
  const { w, pipe } = await start(t);
  w.up = false;
  w.sockets[0].gone();
  const out = pipe.request("POST", "/api/messages", { cid: "c1" });
  await delay(15);
  hide();
  await delay(30);
  w.up = true;
  assert.equal((await out).status, 200);
});

test("back in sight between two tries, it tries now", async (t) => {
  const { w, pipe } = await start(t, { waits: [60_000] });
  w.up = false;
  w.sockets[0].gone();
  pipe.request("GET", "/api/state").catch(() => {});
  hide();
  w.up = true;
  const n = w.sockets.length;
  show(true);
  assert.equal(w.sockets.length, n + 1);
  assert.equal((await pipe.request("GET", "/b")).status, 200);
});

test("an unnamed POST still on its way isn't given up by a new connection on return", async (t) => {
  const { w, pipe } = await start(t);
  const out = pipe.request("POST", "/never", { text: "no name" });
  out.catch(() => {});
  await delay(20);
  hide();
  await delay(60);
  show(true);
  assert.equal(w.sockets.length, 1);
  assert.equal((await pipe.request("GET", "/b")).status, 200);
});

for (const [when, before] of [
  ["after the socket opened", false],
  ["before the socket opened", true],
])
  test(`hidden ${when} and back before the handshake is done: the heartbeat still starts`, async (t) => {
    const w = world();
    let answer;
    const Socket = w.WebSocket;
    w.WebSocket = class extends Socket {
      queue = new Promise((r) => {
        answer = r;
      }); // the room takes its time to answer the handshake
    };
    if (before) hide();
    const pipe = open(LINK, { WebSocket: w.WebSocket, waits: [10], pingEvery: 30, timeout: 3000 });
    t.after(() => {
      pipe.close();
      show(true);
    });
    await delay(5);
    hide();
    show(true);
    answer();
    assert.equal((await pipe.request("GET", "/a")).status, 200);
    await delay(110);
    assert.ok(w.pings >= 2, `${w.pings} pings`);
    assert.equal(w.sockets.length, 1);
  });

test("the event that said the page was hidden never came: heartbeat and reconnecting stop, and start on return", async (t) => {
  const { w, pipe } = await start(t);
  slip(false);
  await delay(50);
  const n = w.pings;
  await delay(80);
  assert.equal(w.pings, n);
  w.sockets.at(-1).gone();
  await delay(40);
  assert.equal(w.sockets.length, 1);
  show(true);
  assert.equal(w.sockets.length, 2);
  assert.equal((await pipe.request("GET", "/a")).status, 200);
  await delay(80);
  assert.ok(w.pings > n);
});

test("a connection that goes as the page is found to be back is replaced by one, not two", async (t) => {
  const { w, pipe } = await start(t);
  hide();
  await delay(40);
  slip(true);
  w.sockets[0].gone();
  await delay(60);
  assert.equal(w.sockets.length, 2);
  assert.equal((await pipe.request("GET", "/a")).status, 200);
});

test("closing stops the heartbeat and the listening", async (t) => {
  const { w, pipe } = await start(t);
  pipe.close();
  const n = w.pings;
  hide();
  show(true);
  await delay(80);
  assert.equal(w.pings, n);
  assert.equal(w.sockets.length, 1);
});
