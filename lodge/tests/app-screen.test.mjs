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
let session;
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
      n: posts.length,
      at: 1,
      kind: "human",
      email: me,
      ...body,
      session: undefined, // the lodge says it in the state, not here
    };
    if (session) state.sessions = { ...state.sessions, [m.thread || m.id]: session };
    state.messages = [...state.messages, m];
    return json(m);
  }
  if (url.startsWith("/api/sessions")) return json({ sessions: [] });
  if (url.startsWith("/api/state")) return json(state);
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
