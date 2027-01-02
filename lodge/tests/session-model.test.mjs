// Unit and disposable-DOM checks for session-stream model, QuoteCard in both Message layouts, and TrustedSite handoff.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
for (const key of [
  "window",
  "document",
  "navigator",
  "location",
  "history",
  "localStorage",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "MessageEvent",
  "CustomEvent",
]) {
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);

const me = "pal@example.com";
const ses1 = "alpha-plucky-oak-a1b2c3";
const ses2 = "alpha-quiet-pine-d4e5f6";

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const {
  buildSessionStream,
  canonicalSitePage,
  isReplyMsg,
  newestWoltChat,
  parsePageQuoteMessage,
  readEmbedQuery,
  replyCount,
  shortSession,
} = await vite.ssrLoadModule("/src/sessionModel.ts");
const { unread } = await vite.ssrLoadModule("/src/Threads.tsx");
const { Message } = await vite.ssrLoadModule("/src/Message.tsx");
const { TrustedSite } = await vite.ssrLoadModule("/src/Lodge.tsx");
const { postChatFiles, postChatVoice } = await vite.ssrLoadModule("/src/room.ts");

test.after(async () => {
  await vite.close();
  dom.window.close();
});

async function mount(t, element) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}

test("canonicalSitePage and parsePageQuoteMessage validate paths and quotes cleanly", () => {
  assert.equal(
    canonicalSitePage("/wolt/alpha/site/plans/spec.html?v=1#s2", "alpha"),
    "/wolt/alpha/site/plans/spec.html",
  );
  assert.equal(
    canonicalSitePage("/wolt/alpha/site/my%20notes/day%201.html", "alpha"),
    "/wolt/alpha/site/my notes/day 1.html",
  );
  assert.equal(canonicalSitePage("/wolt/alpha/site", "alpha"), "/wolt/alpha/site/");
  assert.equal(canonicalSitePage("/wolt/alpha/site/../secret.html", "alpha"), "");
  assert.equal(canonicalSitePage("/wolt/alpha/site/%2e%2e/secret.html", "alpha"), "");
  assert.equal(canonicalSitePage("/wolt/beta/site/index.html", "alpha"), "");
  assert.equal(shortSession("alpha", ses1), "plucky-oak");

  const parsed = parsePageQuoteMessage(
    {
      shellphone: 1,
      type: "page-quote",
      wolt: "alpha",
      page: "/wolt/alpha/site/docs/guide.html",
      quote: "First\r\nSecond\u0007\tTab",
    },
    "alpha",
  );
  assert.deepEqual(parsed, {
    wolt: "alpha",
    page: "/wolt/alpha/site/docs/guide.html",
    quote: "First\nSecond\tTab",
  });
  assert.equal(
    parsePageQuoteMessage({ shellphone: 1, type: "page-quote", wolt: "beta", page: "/wolt/beta/site/" }, "alpha"),
    null,
  );
  assert.deepEqual(readEmbedQuery("?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2F&thread=srv_42"), {
    wolt: "alpha",
    page: "/wolt/alpha/site/",
    quote: "",
    hasQuote: false,
    thread: "srv_42",
  });
  assert.equal(readEmbedQuery("?wolt=alpha&thread=bad/slash").thread, "");
});

test("buildSessionStream leaves shared rooms untouched and interleaves lodge session threads", () => {
  const roots = [
    { id: "c1", n: 1, at: 10, kind: "human", email: me, text: "Start session" },
    {
      id: "c2",
      n: 3,
      at: 30,
      kind: "human",
      email: me,
      text: "Question on quote",
      origin: { page: "/wolt/alpha/site/spec.html", quote: "Quoted line" },
    },
    { id: "c3", n: 5, at: 50, kind: "human", email: me, text: "Hydrated origin thread" },
    {
      id: "c4",
      n: 6,
      at: 60,
      kind: "human",
      email: me,
      text: "Other session thread",
      origin: { page: "/wolt/alpha/site/other.html", quote: "Other" },
    },
  ];
  const replies = new Map([
    [
      "c1",
      [
        { id: "m2", n: 2, at: 20, kind: "wolt", wolt: "alpha", thread: "c1", text: "Primary reply 1" },
        { id: "m4", n: 4, at: 40, kind: "human", email: me, thread: "c1", text: "Primary follow-up" },
      ],
    ],
    ["c2", [{ id: "m2r", n: 7, at: 70, kind: "wolt", wolt: "alpha", thread: "c2", text: "Thread reply" }]],
  ]);
  const baseState = {
    title: "lodge",
    me,
    members: { people: [], wolts: [{ wolt: "alpha", creature: "raccoon", owner: me }] },
    working: {},
    seen: {},
    tabs: [],
    who: { c1: { alpha: "in" }, c2: { alpha: "in" }, c3: { alpha: "in" }, c4: { alpha: "in" } },
    sessions: { c1: ses1, c2: ses1, c3: ses1, c4: ses2 },
    origins: { c3: { page: "/wolt/alpha/site/arch.html", preview: "Preview quote" } },
  };

  const shared = buildSessionStream("c1", roots, replies, { ...baseState, lodge: false });
  assert.equal(shared.mode, "plain");
  assert.deepEqual(
    shared.list.map((m) => m.id),
    ["c1", "m2", "m4"],
  );

  const stream = buildSessionStream("c1", roots, replies, { ...baseState, lodge: true });
  assert.equal(stream.mode, "stream");
  assert.deepEqual(
    stream.list.map((m) => m.id),
    ["c1", "m2", "c2", "m4", "c3"],
  );
  assert.equal(stream.branchIds.has("c2"), true);
  assert.equal(stream.branchIds.has("c3"), true);
  assert.equal(stream.branchIds.has("c4"), false);
  assert.equal(stream.branchReplies.get("c2").length, 1);

  const threadView = buildSessionStream("c2", roots, replies, { ...baseState, lodge: true });
  assert.equal(threadView.mode, "thread");
  assert.equal(threadView.parentChatId, "c1");
  assert.equal(threadView.session, ses1);

  // I6: a second ordinary non-origin chat on the same session stays unlocked (mode: "stream"), never mode: "thread"
  const rootsWithSecondChat = [
    ...roots,
    { id: "c5", n: 12, at: 120, kind: "human", email: me, text: "Second ordinary chat on ses1" },
  ];
  const stateWithSecond = {
    ...baseState,
    lodge: true,
    who: { ...baseState.who, c5: { alpha: "in" } },
    sessions: { ...baseState.sessions, c5: ses1 },
  };
  const secondOrdinary = buildSessionStream("c5", rootsWithSecondChat, replies, stateWithSecond);
  assert.equal(secondOrdinary.mode, "stream");
  assert.equal(secondOrdinary.parentChatId, "c5");

  const withNote = [
    { id: "n1", n: 8, at: 80, kind: "wolt", wolt: "alpha", text: "", meta: { note: "switch", session: ses1 } },
    { id: "n2", n: 8.2, at: 81, kind: "wolt", wolt: "alpha", text: "", meta: { note: "new", session: ses1 } },
    { id: "n3", n: 8.4, at: 82, kind: "wolt", wolt: "alpha", text: "", meta: { note: "queued", session: ses1 } },
    { id: "a1", n: 9, at: 85, kind: "activity", activity: "joined" },
    { id: "p1", n: 9.5, at: 86, kind: "patch", text: "edit" },
  ];
  assert.equal(isReplyMsg(withNote[0]), false);
  assert.equal(isReplyMsg(withNote[3]), false);
  assert.equal(isReplyMsg(withNote[4]), false);
  assert.equal(replyCount(withNote), 0);
  assert.equal(unread(withNote, 0, me), false, "routing notes, patches, and activity do not trigger unread badges");
  const withLodgeWarn = [
    ...withNote,
    {
      id: "nw",
      n: 9.8,
      at: 88,
      kind: "wolt",
      wolt: "alpha",
      text: "not sent: that session is gone",
      meta: { note: "lodge", icon: "gone" },
    },
  ];
  assert.equal(replyCount(withLodgeWarn), 0, "lodge error notice is a divider, not a chat bubble count");
  assert.equal(unread(withLodgeWarn, 8, me), true, "K1: lodge admission/error notes still mark the chat unread");
  const withReal = [...withNote, { id: "r1", n: 10, at: 90, kind: "wolt", wolt: "alpha", text: "Real answer" }];
  assert.equal(replyCount(withReal), 1);
  assert.equal(unread(withReal, 8, me), true);
});

test("Message renders QuoteCard in both lodge rows and compact room layouts", async (t) => {
  const msg = {
    id: "q1",
    n: 1,
    at: 100,
    kind: "human",
    email: me,
    text: "Does this hold?",
    origin: { page: "/wolt/alpha/site/plans/spec.html", quote: "Pinned quote passage" },
  };
  const baseCtx = {
    me,
    person: () => ({ email: me, name: "Pal", color: "#b85c38" }),
    wolts: [{ wolt: "alpha", creature: "raccoon", owner: me }],
    people: [{ email: me, name: "Pal", color: "#b85c38" }],
    seen: {},
    all: [msg],
    view: () => {},
  };
  for (const rows of [true, false]) {
    const host = await mount(t, React.createElement(Message, { m: msg, ctx: { ...baseCtx, rows }, firstOfRun: true }));
    assert.ok(host.querySelector("[data-quote-card]"), `QuoteCard rendered when rows=${rows}`);
    assert.match(host.textContent, /plans\/spec\.html/);
    assert.match(host.textContent, /Pinned quote passage/);
  }
});

test("TrustedSite acknowledges same-origin page-quote messages and ignores untrusted origins", async (t) => {
  const received = [];
  const acks = [];
  const host = await mount(
    t,
    React.createElement(TrustedSite, {
      base: "https://lodge.example",
      wolt: "alpha",
      onQuote: (o) => received.push(o),
    }),
  );
  const iframe = host.querySelector("iframe");
  assert.ok(iframe);
  const fakeWin = { postMessage: (msg, origin) => acks.push({ msg, origin }) };
  Object.defineProperty(iframe, "contentWindow", { value: fakeWin, configurable: true });

  await act(async () => {
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://evil.example",
        source: fakeWin,
        data: { shellphone: 1, type: "page-quote", wolt: "alpha", page: "/wolt/alpha/site/a.html", quote: "No" },
      }),
    );
  });
  assert.equal(received.length, 0);

  await act(async () => {
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://lodge.example",
        source: fakeWin,
        data: {
          shellphone: 1,
          type: "page-quote",
          id: "q-trusted-1",
          wolt: "alpha",
          page: "/wolt/alpha/site/a.html",
          quote: "Yes",
        },
      }),
    );
  });
  assert.deepEqual(received, [{ page: "/wolt/alpha/site/a.html", quote: "Yes" }]);
  assert.deepEqual(acks, [
    { msg: { shellphone: 1, type: "page-quote-ack", id: "q-trusted-1" }, origin: "https://lodge.example" },
  ]);
});

test("postChatFiles and postChatVoice say everything in the body and nothing in the address", async () => {
  const seen = [];
  globalThis.XMLHttpRequest = class {
    constructor() {
      this.upload = {};
    }
    open(_m, u) {
      this.url = u;
    }
    setRequestHeader() {}
    getResponseHeader() {
      return "application/json";
    }
    send(body) {
      seen.push({ url: this.url, body });
      this.status = 200;
      this.responseText = JSON.stringify({ id: "u1", n: 99, at: 1, kind: "human" });
      this.onload();
    }
  };
  await postChatFiles(
    {
      files: [new File(["hi"], "my note.txt", { type: "text/plain" })],
      text: "attached\nwith a second line",
      cid: "cf1",
      wolt: "alpha",
      session: "recent",
      origin: { page: "/wolt/alpha/site/doc.html", quote: "Quote A" },
    },
    () => {},
  );
  await postChatVoice(
    {
      blob: new Blob(["audio"], { type: "audio/webm" }),
      type: "audio/webm",
      seconds: 3.2,
      peaks: [1, 50, 99],
      cid: "cv1",
      wolt: "alpha",
      session: ses1,
      origin: { page: "/wolt/alpha/site/doc.html", quote: "Quote B" },
    },
    () => {},
  );
  await postChatFiles({ files: [new File(["x"], "a.txt")], text: "", cid: "cf2", group: ["beta", "gamma"] }, () => {});
  await postChatFiles(
    { files: [new File(["x"], "a.txt")], text: "", cid: "cf3", thread: "t1", wolt: "beta" },
    () => {},
  );
  // The address is written to the lodge's log: it carries no word of the owner's, and nothing else either.
  assert.deepEqual(
    seen.map((s) => s.url),
    ["/api/files", "/api/voice", "/api/files", "/api/files"],
  );
  // The body is one line of JSON, then the bytes exactly as they were.
  const whole = await Promise.all(seen.map((s) => s.body.text()));
  const said = whole.map((t) => JSON.parse(t.slice(0, t.indexOf("\n"))));
  assert.deepEqual(
    whole.map((t) => t.slice(t.indexOf("\n") + 1)),
    ["hi", "audio", "x", "x"],
  );
  assert.deepEqual(said[0], {
    files: [{ name: "my note.txt", size: 2 }],
    cid: "cf1",
    text: "attached\nwith a second line",
    wolt: "alpha",
    session: "recent",
    page: "/wolt/alpha/site/doc.html",
    quote: "Quote A",
  });
  assert.deepEqual(said[1], {
    type: "audio/webm",
    seconds: 3.2,
    peaks: [1, 50, 99],
    cid: "cv1",
    wolt: "alpha",
    session: ses1,
    page: "/wolt/alpha/site/doc.html",
    quote: "Quote B",
  });
  assert.deepEqual(said[2], { files: [{ name: "a.txt", size: 1 }], cid: "cf2", text: "", group: ["beta", "gamma"] });
  assert.deepEqual(said[3], { files: [{ name: "a.txt", size: 1 }], cid: "cf3", text: "", thread: "t1" });
});

test("newestWoltChat picks the 1:1 chat with the newest real human or wolt message, ignoring groups and system notes", () => {
  const roots = [
    { id: "c_dec17", n: 1, at: 100, kind: "human", email: me, text: "Old background chat" },
    { id: "c_jan01", n: 2, at: 200, kind: "human", email: me, text: "Main chat root" },
    {
      id: "c_wake",
      n: 3,
      at: 900,
      kind: "wolt",
      wolt: "alpha",
      text: "alpha is waking up",
      meta: { note: "lodge" },
    },
    { id: "g1", n: 4, at: 950, kind: "human", email: me, text: "Group root" },
  ];
  const replies = new Map([
    [
      "c_dec17",
      [{ id: "n_old", n: 5, at: 800, kind: "wolt", wolt: "alpha", text: "", meta: { note: "switch", session: ses2 } }],
    ],
    ["c_jan01", [{ id: "r_jan", n: 6, at: 500, kind: "wolt", wolt: "alpha", thread: "c_jan01", text: "Real reply" }]],
    ["g1", [{ id: "r_grp", n: 7, at: 999, kind: "wolt", wolt: "alpha", thread: "g1", text: "Group reply" }]],
  ]);
  const state = {
    title: "lodge",
    me,
    lodge: true,
    members: { people: [], wolts: [{ wolt: "alpha", creature: "raccoon", owner: me }] },
    working: {},
    seen: {},
    tabs: [],
    groups: { g1: { gid: "g1", lead: "alpha", members: ["alpha", "beta"], closed: false } },
    who: {
      c_dec17: { alpha: "in" },
      c_jan01: { alpha: "in" },
      c_wake: { alpha: "in" },
      g1: { alpha: "in", beta: "in" },
    },
    sessions: { c_dec17: ses2, c_jan01: ses1, c_wake: "alpha-empty-wake-000000" },
    origins: {},
  };
  assert.deepEqual(newestWoltChat("alpha", roots, replies, state), { id: "c_jan01", session: ses1, origin: undefined });
  assert.deepEqual(newestWoltChat("alpha", roots, replies, state, ses2), {
    id: "c_dec17",
    session: ses2,
    origin: undefined,
  });
  assert.equal(newestWoltChat("beta", roots, replies, state), null);
});
