// The chat opened by an app's wolt button: it hears one parent, says only that it is ready, and sends what it shows.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const APP = "https://lessons.example";
const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/lodge-embed?app=lessons&wolt=beta&thread=c9",
});
for (const key of ["window", "document", "navigator", "location", "history", "localStorage", "HTMLElement"].concat(
  ["HTMLTextAreaElement", "Element", "Node", "NodeList", "HTMLCollection", "Event", "MouseEvent", "KeyboardEvent"],
  ["MessageEvent", "CustomEvent"],
))
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.visualViewport = null;
window.scrollTo = () => {};
Element.prototype.scrollTo = () => {};
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;
window.matchMedia = (media) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} });
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const me = "pal@example.com";
const posts = [];
let allowed = true;
let broken = 0;
let stateBroken = 0;
let session;
let stateDelayMs = 0;
let paginateState = false;
let holdState = null;
let holdBatch2 = null;
let sessionsFor = (_url) => [];
const state = {
  title: "lodge",
  me,
  host: me,
  lodge: true,
  members: {
    people: [{ email: me, name: "Pal", color: "#b85c38" }],
    wolts: ["beta", "alpha"].map((wolt) => ({ wolt, creature: "raccoon", owner: me })),
  },
  working: {},
  seen: {},
  tabs: [],
  groups: {},
  origins: {},
  sessions: { c9: "beta-old-oak-a1b2c3" },
  who: { c9: { beta: "in" } },
  messages: [{ id: "c9", n: 0.5, at: 1, kind: "human", email: me, text: "a private chat with beta" }],
};
const json = (d, status = 200) =>
  new Response(JSON.stringify(d), { status, headers: { "Content-Type": "application/json" } });
globalThis.fetch = async (input, init = {}) => {
  const url = String(input);
  if (url.startsWith("/api/embed-app") && broken) return json({ error: "no answer" }, broken);
  if (url.startsWith("/api/embed-app"))
    return allowed ? json({ app: "lessons", origin: APP, wolt: "alpha" }) : json({ error: "no" }, 404);
  if (url.startsWith("/api/messages")) {
    const body = JSON.parse(init.body);
    posts.push(body);
    const m = {
      id: `s${posts.length}`,
      cid: body.cid,
      n: 100 + posts.length,
      at: 100 + posts.length,
      kind: "human",
      email: me,
      ...body,
      session: undefined, // the lodge says it in the state, not here
    };
    if (session) state.sessions = { ...state.sessions, [m.thread || m.id]: session };
    state.messages = [...state.messages, m];
    return json(m);
  }
  if (url.startsWith("/api/sessions")) return json({ sessions: sessionsFor(url) });
  if (url.startsWith("/api/state")) {
    if (stateBroken) return new Response("The Lodge page is not answering.", { status: stateBroken });
    if (holdState) await holdState;
    if (stateDelayMs > 0) await new Promise((r) => setTimeout(r, stateDelayMs));
    if (paginateState) {
      const after = Number(new URL(url, "https://lodge.example").searchParams.get("after") || "0");
      if (after > 0 && holdBatch2) await holdBatch2;
      else if (after > 0) await new Promise((r) => setTimeout(r, 70));
      return json({ ...state, messages: state.messages.filter((m) => m.n > after).slice(0, 500) });
    }
    return json(state);
  }
  return json({ ok: true });
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { EmbedChat } = await vite.ssrLoadModule("/src/EmbedChat.tsx");
const { parseAppScreen, appOf } = await vite.ssrLoadModule("/src/appScreen.ts");
test.after(async () => {
  await vite.close();
  dom.window.close();
});
const { readEmbedQuery } = await vite.ssrLoadModule("/src/sessionModel.ts");
const wait = (ms = 60) => act(async () => new Promise((r) => setTimeout(r, ms)));

test("an app's note is capped plain text and nothing else gets through", () => {
  const s = parseAppScreen(
    { shellphone: 1, type: "app-screen", screen: { title: "a\n b", note: "n".repeat(900), wolt: "beta", app: "evil" } },
    "lessons",
  );
  assert.deepEqual(Object.keys(s).sort(), ["app", "note", "title"]);
  assert.equal(s.app, "lessons");
  assert.equal(s.title, "a b");
  assert.equal(s.note.length, 600);
  for (const bad of [null, "x", { type: "app-screen", screen: {} }, { shellphone: 1, type: "page-quote", quote: "x" }])
    assert.equal(parseAppScreen(bad, "lessons"), null);
  assert.equal(appOf("?wolt=a"), "");
  assert.equal(appOf("?app=a&app=b"), "?");
});

test("an address the app's page wrote itself picks no chat, wolt, page or quote", () => {
  const nothing = { wolt: "", page: "", quote: "", hasQuote: false, thread: "" };
  const draft = "wolt=beta&page=%2Fwolt%2Fbeta%2Fsite%2Fx.html&quote=made%20up";
  for (const more of ["thread=c9", draft]) {
    assert.deepEqual(readEmbedQuery(`?app=lessons&${more}`), nothing);
    assert.deepEqual(readEmbedQuery(`?${more}&app=`), nothing);
    assert.notDeepEqual(readEmbedQuery(`?${more}`), nothing, "a site page still says them");
  }
});

test("the framed chat trusts the lodge's record of the app, not the app", async () => {
  const said = [];
  const parent = { postMessage: (msg, origin) => said.push({ msg, origin }) };
  Object.defineProperty(window, "parent", { value: parent, configurable: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(React.createElement(EmbedChat)));
  await wait();
  const tell = async (screen, from = {}) => {
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent("message", {
          origin: APP,
          source: parent,
          data: { shellphone: 1, type: "app-screen", screen },
          ...from,
        }),
      );
    });
    await wait(20);
  };
  const send = async (words) => {
    const box = host.querySelector("[data-composer] textarea");
    await act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(box, words);
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () =>
      host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );
    await wait();
  };

  assert.notEqual(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.doesNotMatch(host.textContent, /a private chat with beta/);

  await tell({ title: "Not the app" }, { origin: "https://evil.example" });
  await tell({ title: "Not the parent" }, { source: { postMessage() {} } });
  await tell({ title: "Same origin as the lodge" }, { origin: "https://lodge.example" });
  assert.equal(host.querySelector("[data-quote-card]"), null);

  await tell({ title: "Lesson 11", note: "Question 1", quote: "the mask" });
  assert.match(host.textContent, /lessons · Lesson 11/);
  await send("why?");
  assert.deepEqual(posts[0].who, { alpha: "in" }, "the app's keeper, whatever the address says");
  assert.equal(posts[0].thread, undefined, "not a reply in the chat its address named");
  assert.equal(posts[0].origin, undefined);
  assert.deepEqual(posts[0].screen, { app: "lessons", title: "Lesson 11", note: "Question 1", quote: "the mask" });

  await send("and?");
  assert.equal(posts[1].screen.title, "Lesson 11");
  assert.equal(posts[1].screen.quote, undefined, "a selection goes with one message");

  await act(async () =>
    host
      .querySelector(`[aria-label="Don't send what's on screen"]`)
      .dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await send("just me");
  assert.equal(posts[2].screen, undefined, "taken off, it is not sent");
  await tell({ title: "Lesson 11", note: "Question 1, half an answer" });
  await send("still just me");
  assert.equal(posts[3].screen, undefined, "a note that changes on the same screen stays off");
  await tell({ title: "Lesson 11", note: "Question 1, half an answer", quote: "one line" });
  await send("this line");
  assert.deepEqual(posts[4].screen, { app: "lessons", title: "Lesson 11", quote: "one line" }, "picked text, no note");
  await tell({ title: "Lesson 12" });
  assert.match(host.textContent, /lessons · Lesson 12/, "another screen brings it back");

  for (const status of [401, 500]) {
    broken = status;
    await send(`while the lodge says ${status}`);
    assert.equal(posts.length, 5, "no answer is not a yes");
    assert.match(host.textContent, /didn't confirm this app/);
  }
  broken = 0;

  session = "alpha-new-elm-d4e5f6";
  await tell({ title: "Lesson 12", note: "Question 3" });
  await send("first in this session");
  assert.equal(posts[5].screen.note, "Question 3");
  assert.equal(
    host.querySelector(`[aria-label="Don't send what's on screen"]`),
    null,
    "said once, it is not said again",
  );
  await send("same screen");
  assert.equal(posts[6].screen, undefined);
  await tell({ title: "Lesson 12", note: "Question 3, answered" });
  await send("and now?");
  assert.equal(posts[7].screen.note, "Question 3, answered", "a changed note goes along again");

  const tap = (label) =>
    act(async () =>
      host.querySelector(`[aria-label="${label}"]`).dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );
  const before = said.length;
  await tap("Expand chat");
  await act(async () => {
    const data = { shellphone: 1, type: "embed-size", big: true };
    window.dispatchEvent(new MessageEvent("message", { origin: APP, source: parent, data }));
  });
  await tap("Compact chat");
  await tap("Close chat");
  assert.deepEqual(
    said.splice(before).map((s) => [s.origin, s.msg]),
    [
      [APP, { shellphone: 1, type: "embed-expand", expanded: true }],
      [APP, { shellphone: 1, type: "embed-expand", expanded: false }],
      [APP, { shellphone: 1, type: "embed-close" }],
    ],
  );

  // a voice note being recorded stops, unsent, when the app's drawer closes around it
  let live = 0;
  const track = { stop: () => live-- };
  const getUserMedia = async () => {
    live++;
    return { getTracks: () => [track] };
  };
  Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia }, configurable: true });
  globalThis.MediaRecorder = window.MediaRecorder = class {
    state = "inactive";
    start() {
      this.state = "recording";
    }
    stop() {
      this.state = "inactive";
      this.ondataavailable({ data: new Blob(["sound"], { type: "audio/webm" }) });
      this.onstop();
    }
  };
  for (let round = 0; round < 2; round++) {
    await tap("Talk");
    await wait();
    assert.ok(host.querySelector('[role="dialog"][aria-label="Listening"]'));
    assert.equal(live, 1);
    await act(async () => {
      const data = { shellphone: 1, type: "embed-hidden" };
      window.dispatchEvent(new MessageEvent("message", { origin: APP, source: parent, data }));
    });
    await wait();
    assert.equal(host.querySelector('[role="dialog"][aria-label="Listening"]'), null);
    assert.equal(live, 0, "the microphone is let go");
  }
  assert.equal(posts.length, 8);

  allowed = false;
  await send("after it was shared");
  assert.equal(posts.length, 8, "nothing leaves once the app may not open the chat");
  assert.match(host.textContent, /can’t open the chat/);

  assert.ok(said.length > 0);
  for (const { msg, origin } of said) {
    assert.equal(origin, APP);
    assert.deepEqual(msg, { shellphone: 1, type: "embed-ready" }, "no chat, session or message id goes to the app");
  }
  await act(async () => root.unmount());
});

const BUTTON_JS = readFileSync(new URL("../../public/static/wolt-shell/app-button.js", import.meta.url), "utf8");
const LODGE_ORIGIN = "https://lodge.example";

function mountAppButton(t) {
  const page = new JSDOM(
    '<!doctype html><html><head><title>Lesson 11</title></head><body><p id="copy">the mask</p><button id="under" type="button">Enter</button></body></html>',
    { url: `${APP}/lesson/11`, runScripts: "outside-only", pretendToBeVisual: true },
  );
  const win = page.window;
  t.after(() => win.close());

  let now = 0;
  let seq = 1;
  const timers = new Map();
  const addTimer = (fn, ms, repeat) => {
    const id = seq++;
    timers.set(id, { fn, at: now + Math.max(0, Number(ms) || 0), ms: Math.max(1, Number(ms) || 1), repeat });
    return id;
  };
  win.setTimeout = (fn, ms) => addTimer(fn, ms, false);
  win.clearTimeout = (id) => timers.delete(id);
  win.setInterval = (fn, ms) => addTimer(fn, ms, true);
  win.clearInterval = (id) => timers.delete(id);
  const advance = (ms) => {
    const end = now + ms;
    while (true) {
      let pick = null;
      let pickId = 0;
      for (const [id, entry] of timers) {
        if (entry.at <= end && (!pick || entry.at < pick.at || (entry.at === pick.at && id < pickId))) {
          pick = entry;
          pickId = id;
        }
      }
      if (!pick) break;
      now = pick.at;
      if (pick.repeat) pick.at = now + pick.ms;
      else timers.delete(pickId);
      pick.fn();
    }
    now = end;
  };

  let shadow = null;
  const origAttach = win.HTMLElement.prototype.attachShadow;
  win.HTMLElement.prototype.attachShadow = function (init) {
    assert.equal(init.mode, "closed");
    shadow = origAttach.call(this, init);
    return shadow;
  };
  const posted = [];
  const frameWin = { postMessage: (msg, target) => posted.push([JSON.parse(JSON.stringify(msg)), target]) };
  const origCreate = win.document.createElement.bind(win.document);
  win.document.createElement = (tag, opts) => {
    const el = origCreate(tag, opts);
    if (String(tag).toLowerCase() === "iframe") {
      let src = "";
      Object.defineProperty(el, "src", {
        get: () => src,
        set: (v) => {
          src = String(v);
        },
        configurable: true,
      });
      Object.defineProperty(el, "contentWindow", { value: frameWin, configurable: true });
    }
    return el;
  };

  win.eval(BUTTON_JS);
  win.woltButton({ app: "lessons", lodge: LODGE_ORIGIN, wolt: "alpha", face: null });
  const host = win.document.getElementById("wolt-button-host");
  assert.ok(host && shadow);
  assert.equal(host.shadowRoot, null, "shadow root stays closed to the app");
  return {
    win,
    host,
    shadow,
    open: shadow.querySelector(".open"),
    drawer: shadow.querySelector(".drawer"),
    bar: shadow.querySelector(".bar"),
    close: shadow.querySelector(".close"),
    cover: shadow.querySelector(".cover"),
    posted,
    advance,
    fromFrame: (data) =>
      win.dispatchEvent(new win.MessageEvent("message", { origin: LODGE_ORIGIN, source: frameWin, data })),
  };
}

test("closing by either X covers the page for 500 ms, swallows taps, and returns focus to the wolt button", (t) => {
  const b = mountAppButton(t);
  let leaked = 0;
  for (const kind of ["pointerdown", "touchstart", "mousedown", "click", "dblclick"])
    b.win.document.body.addEventListener(kind, () => leaked++);

  assert.equal(b.cover.hidden, true);
  b.open.click();
  assert.equal(b.drawer.hidden, false);

  // 1) Our own fallback bar's X
  b.close.click();
  leaked = 0;
  assert.equal(b.drawer.hidden, true);
  assert.equal(b.open.hidden, false);
  assert.equal(b.cover.hidden, false);
  assert.equal(b.shadow.activeElement, b.open);
  for (const kind of ["pointerdown", "touchstart", "touchend", "mousedown", "click", "dblclick"]) {
    const ev = new b.win.Event(kind, { bubbles: true, cancelable: true, composed: true });
    b.cover.dispatchEvent(ev);
    assert.equal(ev.defaultPrevented, true, `${kind} is prevented on the cover`);
  }
  assert.equal(leaked, 0, "swallowed taps never bubble out to the app");
  assert.equal(b.shadow.activeElement, b.open);
  b.advance(499);
  assert.equal(b.cover.hidden, false);
  b.advance(1);
  assert.equal(b.cover.hidden, true);

  // 2) "embed-close" from the chat's frame
  b.open.click();
  b.fromFrame({ shellphone: 1, type: "embed-ready" });
  assert.equal(b.bar.hidden, true);
  const before = b.posted.length;
  b.fromFrame({ shellphone: 1, type: "embed-close" });
  leaked = 0;
  assert.deepEqual(b.posted[before], [{ shellphone: 1, type: "embed-hidden" }, LODGE_ORIGIN]);
  assert.equal(b.drawer.hidden, true);
  assert.equal(b.cover.hidden, false);
  assert.equal(b.shadow.activeElement, b.open);
  const secondTap = new b.win.MouseEvent("click", { bubbles: true, cancelable: true, composed: true });
  b.cover.dispatchEvent(secondTap);
  assert.equal(secondTap.defaultPrevented, true);
  assert.equal(leaked, 0);
  b.advance(500);
  assert.equal(b.cover.hidden, true);
});

test("closing with Escape puts up no cover", (t) => {
  const b = mountAppButton(t);
  b.open.click();
  assert.equal(b.drawer.hidden, false);
  b.win.document.dispatchEvent(new b.win.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  assert.equal(b.drawer.hidden, true);
  assert.equal(b.cover.hidden, true);
  assert.equal(b.shadow.activeElement, b.open);
});

test("once the cover is gone, the wolt button opens the chat again", (t) => {
  const b = mountAppButton(t);
  b.open.click();
  b.fromFrame({ shellphone: 1, type: "embed-ready" });
  const frame = b.shadow.querySelector("iframe");
  b.fromFrame({ shellphone: 1, type: "embed-close" });
  assert.equal(b.cover.hidden, false);
  b.advance(500);
  assert.equal(b.cover.hidden, true);
  b.open.click();
  assert.equal(b.drawer.hidden, false);
  assert.equal(b.cover.hidden, true);
  assert.equal(b.shadow.querySelector("iframe"), frame, "ready frame is kept and reopened");

  // Reopening from keyboard focus while the cover is still up clears it too
  b.fromFrame({ shellphone: 1, type: "embed-close" });
  assert.equal(b.cover.hidden, false);
  b.open.click();
  assert.equal(b.drawer.hidden, false);
  assert.equal(b.cover.hidden, true);
});

test("selected text survives a tap on the button or the cover, and clears on a tap outside", (t) => {
  const b = mountAppButton(t);
  const copy = b.win.document.getElementById("copy");
  const range = b.win.document.createRange();
  range.selectNodeContents(copy);
  const sel = b.win.getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
  b.win.document.dispatchEvent(new b.win.Event("selectionchange"));

  // A tap on the wolt button collapses the live selection before click, yet keeps the latched quote
  sel.removeAllRanges();
  b.open.dispatchEvent(new b.win.Event("pointerup", { bubbles: true, composed: true }));
  b.advance(60);
  b.open.click();
  b.fromFrame({ shellphone: 1, type: "embed-ready" });
  const screens = () => b.posted.filter(([m]) => m.type === "app-screen").map(([m]) => m.screen);
  assert.equal(screens().at(-1).quote, "the mask");

  // Re-select, close by tap, tap the cover, then after the cover is gone tap outside to clear
  sel.addRange(range);
  b.win.document.dispatchEvent(new b.win.Event("selectionchange"));
  b.fromFrame({ shellphone: 1, type: "embed-close" });
  sel.removeAllRanges();
  b.cover.dispatchEvent(new b.win.Event("pointerup", { bubbles: true, cancelable: true, composed: true }));
  b.advance(500);
  b.open.click();
  assert.equal(screens().at(-1).quote, "the mask", "a tap swallowed by the cover does not clear selected text");

  b.fromFrame({ shellphone: 1, type: "embed-close" });
  b.advance(500);
  copy.dispatchEvent(new b.win.Event("pointerup", { bubbles: true, composed: true }));
  b.advance(60);
  b.open.click();
  assert.equal(screens().at(-1).quote, undefined, "a tap outside with nothing selected clears it");
});

async function mountAppEmbed(t, { clear = true } = {}) {
  allowed = true;
  broken = 0;
  session = undefined;
  if (clear) localStorage.clear();
  history.replaceState(null, "", "/lodge-embed?app=lessons");
  const parent = { postMessage() {} };
  Object.defineProperty(window, "parent", { value: parent, configurable: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  let unmounted = false;
  const unmount = async () => {
    if (unmounted) return;
    unmounted = true;
    await act(async () => root.unmount());
    host.remove();
    Object.defineProperty(window, "parent", { value: window, configurable: true });
  };
  t.after(unmount);
  await act(async () => root.render(React.createElement(EmbedChat)));
  await wait(70);
  const send = async (words) => {
    const box = host.querySelector("[data-composer] textarea");
    assert.ok(box, "composer textarea is present");
    await act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(box, words);
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await act(async () =>
      host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
    );
    await wait(70);
  };
  return { host, send, unmount };
}

test("1. opened from an app with no chat chosen, opens the 1:1 chat with the newest real message and sends into it", async (t) => {
  const sesMain = "alpha-quiet-pine-222222";
  const sesOlder = "alpha-work-oak-111111";
  state.groups = { g1: { gid: "g1", lead: "alpha", members: ["alpha", "beta"], closed: false } };
  state.origins = {};
  state.who = {
    c_old: { alpha: "in" },
    c_same_older: { alpha: "in" },
    c_new: { alpha: "in" },
    g1: { alpha: "in", beta: "in" },
  };
  state.sessions = { c_old: sesOlder, c_same_older: sesMain, c_new: sesMain };
  state.messages = [
    { id: "c_old", n: 1, at: 100, kind: "human", email: me, text: "Old chat on work-oak" },
    { id: "c_same_older", n: 2, at: 200, kind: "human", email: me, text: "First chat on quiet-pine" },
    {
      id: "r_same_older",
      n: 3,
      at: 210,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_same_older",
      text: "Older reply on quiet-pine",
    },
    { id: "c_new", n: 4, at: 500, kind: "human", email: me, text: "Newest 1 Jan question" },
    {
      id: "r_new",
      n: 5,
      at: 520,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_new",
      text: "Newest 1 Jan reply",
    },
    {
      id: "note_old",
      n: 6,
      at: 800,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_old",
      text: "system notice",
      meta: { note: "lodge" },
    },
    { id: "g1", n: 7, at: 900, kind: "human", email: me, text: "Group message newer than everything" },
  ];
  sessionsFor = (url) =>
    url.includes("earlier=1") ? [] : [{ name: sesMain, title: "Quiet pine", summary: "", at: 520, terminal: "" }];

  const { host, send } = await mountAppEmbed(t);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /Newest 1 Jan reply/);
  assert.doesNotMatch(host.textContent, /Older reply on quiet-pine/);
  assert.doesNotMatch(host.textContent, /Group message newer than everything/);

  const before = posts.length;
  await send("Follow up in newest chat");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_new");
});

test("2. busy background sessions with an older chat or no chat do not displace the newest 1:1 chat", async (t) => {
  const sesListener = "alpha-room-listener-999999";
  const sesCron = "alpha-daily-cron-888888";
  const sesJan = "alpha-jan-chat-333333";
  stateDelayMs = 15;
  t.after(() => {
    stateDelayMs = 0;
  });
  state.groups = {};
  state.origins = {};
  state.who = { c_jan01: { alpha: "in" }, c_dec17: { alpha: "in" } };
  state.sessions = { c_jan01: sesJan, c_dec17: sesCron };
  state.messages = [
    { id: "c_jan01", n: 1, at: 50, kind: "human", email: me, text: "Started my main chat" },
    { id: "c_dec17", n: 2, at: 100, kind: "human", email: me, text: "17 December background chat" },
    {
      id: "r_jan01",
      n: 3,
      at: 500,
      kind: "human",
      email: me,
      thread: "c_jan01",
      text: "1 Jan newest human message",
    },
  ];
  sessionsFor = (url) =>
    url.includes("earlier=1")
      ? [{ name: sesJan, title: "Jan chat", summary: "", at: 500, terminal: "" }]
      : [
          { name: sesListener, title: "Room listener", summary: "", at: 9999, terminal: "" },
          { name: sesCron, title: "Daily cron", summary: "", at: 8888, terminal: "" },
        ];

  const { host, send } = await mountAppEmbed(t);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /jan-chat/);
  assert.match(host.textContent, /1 Jan newest human message/);
  assert.doesNotMatch(host.textContent, /17 December background chat/);

  const before = posts.length;
  await send("Wake newest resting chat");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_jan01");

  // Picking another session by hand still switches to it
  await act(async () =>
    host.querySelector('[title="Switch viewed session"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await wait(40);
  const cronBtn = [...document.querySelectorAll("button")].find((b) => /daily-cron/.test(b.textContent));
  assert.ok(cronBtn, "SessionSheet lists live daily-cron session");
  await act(async () => cronBtn.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await wait(40);
  assert.match(host.textContent, /17 December background chat/);
});

test("3. no 1:1 chat with that wolt yet opens a new draft that does not land in a busy background session", async (t) => {
  const sesListener = "alpha-room-listener-999999";
  state.groups = { g1: { gid: "g1", lead: "alpha", members: ["alpha", "beta"], closed: false } };
  state.origins = {};
  state.who = { c_beta: { beta: "in" }, g1: { alpha: "in", beta: "in" } };
  state.sessions = { c_beta: "beta-old-oak-a1b2c3" };
  state.messages = [
    { id: "c_beta", n: 1, at: 100, kind: "human", email: me, text: "Chat with beta" },
    { id: "g1", n: 2, at: 200, kind: "human", email: me, text: "Group chat including alpha" },
  ];
  sessionsFor = (url) =>
    url.includes("earlier=1")
      ? []
      : [{ name: sesListener, title: "Room listener", summary: "", at: 9999, terminal: "" }];

  const { host, send } = await mountAppEmbed(t);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "draft");
  assert.match(host.textContent, /\+ new session/);
  assert.doesNotMatch(host.textContent, /room-listener/);

  const before = posts.length;
  await send("Start my first chat with alpha");
  assert.equal(posts.length, before + 1);
  assert.deepEqual(posts.at(-1).who, { alpha: "in" });
  assert.equal(posts.at(-1).thread, undefined);
  assert.equal(posts.at(-1).session, "new");
});

test("4. once open, stays on its chat while other chats receive new messages", async (t) => {
  const sesJan = "alpha-jan-chat-333333";
  const sesOther = "alpha-other-elm-444444";
  state.groups = {};
  state.origins = {};
  state.who = { c_same_older: { alpha: "in" }, c_jan01: { alpha: "in" }, c_other: { alpha: "in" } };
  state.sessions = { c_same_older: sesJan, c_jan01: sesJan, c_other: sesOther };
  state.messages = [
    { id: "c_same_older", n: 1, at: 100, kind: "human", email: me, text: "Earlier chat on jan-chat" },
    { id: "c_other", n: 2, at: 200, kind: "human", email: me, text: "Chat on other-elm" },
    { id: "c_jan01", n: 3, at: 500, kind: "human", email: me, text: "Opened newest chat" },
  ];
  sessionsFor = (url) =>
    url.includes("earlier=1")
      ? []
      : [
          { name: sesOther, title: "Other elm", summary: "", at: 900, terminal: "" },
          { name: sesJan, title: "Jan chat", summary: "", at: 500, terminal: "" },
        ];

  const { host, send } = await mountAppEmbed(t);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /Opened newest chat/);
  assert.doesNotMatch(host.textContent, /Chat on other-elm/);

  state.messages = [
    ...state.messages,
    {
      id: "m_other_new",
      n: 50,
      at: 9000,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_other",
      text: "Fresh reply on other-elm",
    },
    {
      id: "m_same_new",
      n: 51,
      at: 9500,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_same_older",
      text: "Fresh reply on same session older chat",
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
  });
  await wait(70);

  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /jan-chat/);
  assert.match(host.textContent, /Opened newest chat/);
  assert.doesNotMatch(host.textContent, /Fresh reply on other-elm/);
  assert.doesNotMatch(host.textContent, /Fresh reply on same session older chat/);

  const before = posts.length;
  await send("Stay right here");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_jan01");
});

test("5. waits for multi-batch >500-message history (rendered apart) before picking the newest chat", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  const sesMid = "alpha-other-elm-444444";
  const sesNew = "alpha-quiet-pine-222222";
  paginateState = true;
  t.after(() => {
    paginateState = false;
  });
  state.groups = {};
  state.origins = {};
  state.who = { c_old: { alpha: "in" }, c_mid: { alpha: "in" }, c_new: { alpha: "in" } };
  state.sessions = { c_old: sesBusy, c_mid: sesMid, c_new: sesNew };
  const msgs = [{ id: "c_old", n: 1, at: 1, kind: "human", email: me, text: "Ancient batch-1 chat" }];
  for (let i = 2; i <= 520; i++) {
    msgs.push({
      id: `f_${i}`,
      n: i,
      at: i,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_old",
      text: `old line ${i}`,
    });
  }
  msgs.push(
    { id: "c_mid", n: 521, at: 521, kind: "human", email: me, text: "Yesterday remembered chat" },
    { id: "c_new", n: 522, at: 522, kind: "human", email: me, text: "Today batch-2 newest chat" },
  );
  state.messages = msgs;
  sessionsFor = (url) =>
    url.includes("earlier=1")
      ? []
      : [
          { name: sesBusy, title: "Listener", summary: "", at: 9999, terminal: "" },
          { name: sesNew, title: "Quiet pine", summary: "", at: 522, terminal: "" },
        ];

  const { host, send } = await mountAppEmbed(t);
  // Batch 1 rendered on its own; let Batch 2 (>500) arrive and settle
  await wait(160);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /quiet-pine/);
  assert.match(host.textContent, /Today batch-2 newest chat/);
  assert.doesNotMatch(host.textContent, /Ancient batch-1 chat/);

  const before = posts.length;
  await send("Reply after batch 2");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_new");
});

test("6. a session picked by hand before the room answers is kept once /api/state arrives", async (t) => {
  const sesMid = "alpha-other-elm-444444";
  const sesNew = "alpha-quiet-pine-222222";
  state.groups = {};
  state.origins = {};
  state.who = { c_mid: { alpha: "in" }, c_new: { alpha: "in" } };
  state.sessions = { c_mid: sesMid, c_new: sesNew };
  state.messages = [
    { id: "c_mid", n: 1, at: 100, kind: "human", email: me, text: "Picked session chat" },
    { id: "c_new", n: 2, at: 500, kind: "human", email: me, text: "Newer unpicked chat" },
  ];
  sessionsFor = (url) =>
    url.includes("earlier=1")
      ? []
      : [
          { name: sesNew, title: "Quiet pine", summary: "", at: 500, terminal: "" },
          { name: sesMid, title: "Other elm", summary: "", at: 100, terminal: "" },
        ];

  let releaseState;
  holdState = new Promise((r) => {
    releaseState = r;
  });
  t.after(() => {
    holdState = null;
    releaseState?.();
  });

  allowed = true;
  broken = 0;
  localStorage.clear();
  const { messages: cachedMsgs, ...cachedState } = state;
  localStorage.setItem("lodge-snapshot", JSON.stringify({ state: cachedState, msgs: cachedMsgs }));
  history.replaceState(null, "", "/lodge-embed?app=lessons");
  const parent = { postMessage() {} };
  Object.defineProperty(window, "parent", { value: parent, configurable: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
    Object.defineProperty(window, "parent", { value: window, configurable: true });
  });
  await act(async () => root.render(React.createElement(EmbedChat)));
  await wait(60);

  // Pick other-elm by hand BEFORE live /api/state resolves
  await act(async () =>
    host.querySelector('[title="Switch viewed session"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await wait(40);
  const pickBtn = [...document.querySelectorAll("button")].find((b) => /other-elm/.test(b.textContent));
  assert.ok(pickBtn, "SessionSheet lists other-elm");
  await act(async () => pickBtn.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await wait(40);
  assert.match(host.textContent, /Picked session chat/);

  // Now let live /api/state resolve: the manual pick must NOT be overwritten
  holdState = null;
  releaseState();
  await wait(80);
  assert.match(host.textContent, /other-elm/);
  assert.match(host.textContent, /Picked session chat/);
  assert.doesNotMatch(host.textContent, /Newer unpicked chat/);

  const box = host.querySelector("[data-composer] textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(box, "Send to picked");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const before = posts.length;
  await act(async () =>
    host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await wait(60);
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_mid");
});

test("7. shows a calm loading line with no composer until all batches load, and shows room errors instead of loading forever", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  const sesNew = "alpha-quiet-pine-222222";
  state.groups = {};
  state.origins = {};
  state.who = { c_old: { alpha: "in" }, c_new: { alpha: "in" } };
  state.sessions = { c_old: sesBusy, c_new: sesNew };
  const msgs = [{ id: "c_old", n: 1, at: 1, kind: "human", email: me, text: "Ancient batch-1 chat" }];
  for (let i = 2; i <= 510; i++) {
    msgs.push({ id: `b_${i}`, n: i, at: i, kind: "wolt", wolt: "alpha", owner: me, thread: "c_old", text: `old ${i}` });
  }
  msgs.push({ id: "c_new", n: 511, at: 511, kind: "human", email: me, text: "Newest batch-2 chat" });
  state.messages = msgs;
  sessionsFor = () => [
    { name: sesBusy, title: "Listener", summary: "", at: 9999, terminal: "" },
    { name: sesNew, title: "Quiet pine", summary: "", at: 511, terminal: "" },
  ];

  // First check: if /api/state fails (502), user sees the room error, not "Loading" forever and no composer
  stateBroken = 502;
  let releaseBatch2;
  const errMount = await mountAppEmbed(t);
  t.after(() => {
    stateBroken = 0;
    paginateState = false;
    holdBatch2 = null;
    releaseBatch2?.();
  });
  assert.match(errMount.host.textContent, /Can't reach the room/);
  assert.doesNotMatch(errMount.host.textContent, /Loading chat/);
  assert.equal(Boolean(errMount.host.querySelector("[data-composer]")), false);
  await errMount.unmount();

  // Second check: while Batch 1 (1..500, state.more=true) is loaded and Batch 2 is held, loading line shows & no composer
  stateBroken = 0;
  paginateState = true;
  holdBatch2 = new Promise((r) => {
    releaseBatch2 = r;
  });
  const { host, send } = await mountAppEmbed(t);
  t.after(() => {
    paginateState = false;
    holdBatch2 = null;
    releaseBatch2?.();
  });
  assert.equal(
    Boolean(host.querySelector("[data-embed-loading]")),
    true,
    "loading view is shown while state.more is true",
  );
  assert.match(host.textContent, /Loading chat/);
  assert.doesNotMatch(host.textContent, /Ancient batch-1 chat/);
  assert.equal(Boolean(host.querySelector("[data-composer]")), false, "no composer before newest chat is known");

  holdBatch2 = null;
  releaseBatch2();
  await wait(90);
  assert.equal(
    Boolean(host.querySelector("[data-embed-loading]")),
    false,
    "loading line goes away once newest chat is known",
  );
  assert.match(host.textContent, /Newest batch-2 chat/);
  const before = posts.length;
  await send("Now safe to send");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_new");
});

test("8. a remembered screen shows at once and does not change chat under typing when newer batches finish loading", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  const sesMid = "alpha-other-elm-444444";
  const sesNew = "alpha-quiet-pine-222222";
  state.groups = {};
  state.origins = {};
  state.who = { c_old: { alpha: "in" }, c_mid: { alpha: "in" }, c_new: { alpha: "in" } };
  state.sessions = { c_old: sesBusy, c_mid: sesMid, c_new: sesNew };
  const full = [{ id: "c_old", n: 1, at: 1, kind: "human", email: me, text: "Ancient chat" }];
  for (let i = 2; i <= 510; i++) {
    full.push({ id: `k_${i}`, n: i, at: i, kind: "wolt", wolt: "alpha", owner: me, thread: "c_old", text: `old ${i}` });
  }
  const midMsg = { id: "c_mid", n: 511, at: 511, kind: "human", email: me, text: "Remembered yesterday chat" };
  full.push(midMsg, { id: "c_new", n: 512, at: 512, kind: "human", email: me, text: "Newer uncached chat" });
  state.messages = full;
  sessionsFor = () => [
    { name: sesNew, title: "Quiet pine", summary: "", at: 512, terminal: "" },
    { name: sesMid, title: "Other elm", summary: "", at: 511, terminal: "" },
  ];

  paginateState = true;
  let releaseState;
  holdState = new Promise((r) => {
    releaseState = r;
  });

  localStorage.clear();
  const { messages: _m, ...cachedState } = state;
  localStorage.setItem(
    "lodge-snapshot",
    JSON.stringify({
      state: {
        ...cachedState,
        sessions: { c_old: sesBusy, c_mid: sesMid },
        who: { c_old: { alpha: "in" }, c_mid: { alpha: "in" } },
      },
      msgs: [full[0], midMsg],
    }),
  );
  const { host } = await mountAppEmbed(t, { clear: false });
  t.after(() => {
    paginateState = false;
    holdState = null;
    releaseState?.();
  });

  assert.equal(
    Boolean(host.querySelector("[data-embed-loading]")),
    false,
    "remembered chat shows at once without loading screen",
  );
  assert.match(host.textContent, /Remembered yesterday chat/);
  const ta = host.querySelector("[data-composer] textarea");
  assert.ok(ta, "composer is ready on the remembered chat");

  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(
      ta,
      "Words typed before loading finishes",
    );
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait(25);

  // Release both paginated batches (including newer c_new): typing must lock c_mid and keep the words
  holdState = null;
  releaseState();
  await wait(180);

  assert.match(host.textContent, /Remembered yesterday chat/);
  assert.doesNotMatch(host.textContent, /Newer uncached chat/);
  const taAfter = host.querySelector("[data-composer] textarea");
  assert.equal(taAfter, ta, "composer never remounts under typing");
  assert.equal(taAfter.value, "Words typed before loading finishes");

  const before = posts.length;
  await act(async () =>
    host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true })),
  );
  await wait(60);
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).thread, "c_mid");
});

test("9. pressing + before the room answers on a wolt with no chats still drafts a new session, not recent", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  state.groups = {};
  state.origins = {};
  state.who = {};
  state.sessions = {};
  state.messages = [];
  sessionsFor = () => [{ name: sesBusy, title: "Listener", summary: "", at: 9999, terminal: "" }];

  let releaseState;
  holdState = new Promise((r) => {
    releaseState = r;
  });

  const { host, send } = await mountAppEmbed(t);
  t.after(() => {
    holdState = null;
    releaseState?.();
  });
  const plus = host.querySelector('[aria-label="Start a new page thread"],[title="Start a new page thread"]');
  assert.ok(plus, "+ button is present in header");
  await act(async () => plus.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await wait(40);

  holdState = null;
  releaseState();
  await wait(80);

  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "draft");
  assert.match(host.textContent, /\+ new session/);
  assert.doesNotMatch(host.textContent, /room-listener/);

  const before = posts.length;
  await send("Draft after early +");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).session, "new");
});

test("10. pressing + while loading when chats exist drafts a new session instead of recent", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  const sesNew = "alpha-quiet-pine-222222";
  state.groups = {};
  state.origins = {};
  state.who = { c_old: { alpha: "in" }, c_new: { alpha: "in" } };
  state.sessions = { c_old: sesBusy, c_new: sesNew };
  const msgs = [{ id: "c_old", n: 1, at: 1, kind: "human", email: me, text: "Ancient chat" }];
  for (let i = 2; i <= 505; i++) {
    msgs.push({
      id: `p_${i}`,
      n: i,
      at: i,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_old",
      text: `line ${i}`,
    });
  }
  msgs.push({ id: "c_new", n: 506, at: 506, kind: "human", email: me, text: "Today chat" });
  state.messages = msgs;
  sessionsFor = () => [{ name: sesBusy, title: "Listener", summary: "", at: 9999, terminal: "" }];

  paginateState = true;
  let releaseBatch2;
  holdBatch2 = new Promise((r) => {
    releaseBatch2 = r;
  });
  const { host, send } = await mountAppEmbed(t);
  t.after(() => {
    paginateState = false;
    holdBatch2 = null;
    releaseBatch2?.();
  });

  const plus = host.querySelector('[aria-label="Start a new page thread"],[title="Start a new page thread"]');
  await act(async () => plus.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await wait(30);
  holdBatch2 = null;
  releaseBatch2();
  await wait(80);

  assert.match(host.textContent, /\+ new session/);
  const before = posts.length;
  await send("New chat from early +");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).session, "new");
});

test("11. sending from a remembered stream before a session is known targets new instead of recent", async (t) => {
  const sesBusy = "alpha-room-listener-999999";
  const pageMsg = { id: "c_page_only", n: 1, at: 100, kind: "human", email: me, text: "Remembered page note" };
  state.groups = {};
  state.origins = { c_page_only: { page: "/wolt/alpha/site/index.html", preview: "q" } };
  state.who = { c_page_only: { alpha: "in" } };
  state.sessions = {};
  state.messages = [pageMsg];
  sessionsFor = () => [{ name: sesBusy, title: "Listener", summary: "", at: 9999, terminal: "" }];

  let releaseState;
  holdState = new Promise((r) => {
    releaseState = r;
  });
  localStorage.clear();
  const { messages: _m, ...cachedState } = state;
  localStorage.setItem("lodge-snapshot", JSON.stringify({ state: cachedState, msgs: [pageMsg] }));
  const { send } = await mountAppEmbed(t, { clear: false });
  t.after(() => {
    holdState = null;
    releaseState?.();
  });

  const before = posts.length;
  await send("First plain message while streamSes is empty");
  assert.equal(posts.length, before + 1);
  assert.equal(posts.at(-1).session, "new");
  holdState = null;
  releaseState();
  await wait(40);
});
