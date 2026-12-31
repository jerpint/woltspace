// The chat opened by an app's wolt button: it hears one parent, says only that it is ready, and sends what it shows.
import assert from "node:assert/strict";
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
let keeper = "alpha"; // the app's wolt, as the lodge has it
let held = null; // a list: each question about the app waits until its entry here is called
let landIn = ""; // a chat the lodge puts a new chat's opener in, as it does for a session that has one already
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
  if (url.startsWith("/api/embed-app") && held) await new Promise((go) => held.push(go));
  if (url.startsWith("/api/embed-app") && broken) return json({ error: "no answer" }, broken);
  if (url.startsWith("/api/embed-app"))
    return allowed ? json({ app: "lessons", origin: APP, wolt: keeper }) : json({ error: "no" }, 404);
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
    if (landIn && !body.thread) m.thread = landIn;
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

  // The app's own bar went when the chat opened, so the chat that may no longer open still has a way out.
  const closing = said.length;
  await tap("Close the chat");
  assert.deepEqual(said.splice(closing), [{ msg: { shellphone: 1, type: "embed-close" }, origin: APP }]);

  assert.ok(said.length > 0);
  for (const { msg, origin } of said) {
    assert.equal(origin, APP);
    assert.deepEqual(msg, { shellphone: 1, type: "embed-ready" }, "no chat, session or message id goes to the app");
  }
  await act(async () => root.unmount());
});

test("the drawer's chat loses no message and reads none behind a closed drawer", async () => {
  allowed = true;
  const parent = { postMessage() {} };
  Object.defineProperty(window, "parent", { value: parent, configurable: true });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const box = () => host.querySelector("[data-composer] textarea");
  const type = (words) =>
    act(async () => {
      Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(box(), words);
      box().dispatchEvent(new Event("input", { bubbles: true }));
    });
  const press = (el) => act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  const send = async (words) => {
    await type(words);
    await press(host.querySelector('[aria-label="Send"]'));
  };
  const from = (type) =>
    act(async () => {
      const data = { shellphone: 1, type };
      window.dispatchEvent(new MessageEvent("message", { origin: APP, source: parent, data }));
    });
  const view = () => host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed");
  const sent = (words) => posts.find((p) => p.text === words);
  const answered = (words) => state.messages.find((m) => m.text === words);

  // 1. Before the lodge has said whose app this is there is no box to type in, and a send that gets through
  // anyway clears nothing and sends nothing. With the answer, the box is there and the words go.
  held = [];
  await act(async () => root.render(React.createElement(EmbedChat)));
  await wait();
  assert.ok(box().closest("[hidden]"), "no box while there is nobody to write to");
  await send("early words");
  await wait();
  assert.equal(sent("early words"), undefined);
  assert.equal(box().value, "early words", "not cleared while there is nowhere to send them");
  for (const go of held.splice(0)) go();
  held = null;
  await wait();
  assert.equal(box().closest("[hidden]"), null);
  await send("words once it is known");
  await wait();
  assert.ok(sent("words once it is known"));
  assert.equal(view(), "stream");

  // 2. A new chat, and a reply written right behind it whose check with the lodge comes back first.
  await press(host.querySelector('[aria-label="Start a new page thread"]'));
  held = [];
  await send("opens a chat");
  await send("right behind it");
  await wait();
  assert.equal(held.length, 2);
  held[1]();
  await wait();
  held[0]();
  held = null;
  await wait(150);
  assert.equal(sent("opens a chat").thread, undefined);
  assert.equal(sent("right behind it").thread, answered("opens a chat").id, "it waited for the chat it replies in");
  assert.doesNotMatch(host.textContent, /didn't send/);

  // 3. A new chat that the lodge puts in a chat the session already has: that chat is shown, not an empty one.
  await press(host.querySelector('[title="Back to session stream"]'));
  await press(host.querySelector('[aria-label="Start a new page thread"]'));
  landIn = answered("opens a chat").id;
  await send("lands in the chat it has");
  await wait(150);
  landIn = "";
  assert.equal(view(), "thread");
  assert.match(host.textContent, /opens a chat/, "the chat it landed in, from its first message");
  assert.match(host.textContent, /lands in the chat it has/);
  await send("and a reply after it");
  await wait(150);
  assert.equal(sent("and a reply after it").thread, answered("opens a chat").id);

  // 4. Behind a closed drawer nothing is marked read; opened again, it is.
  await from("embed-hidden");
  await wait();
  const read = () => JSON.parse(localStorage.getItem("threads-seen") || "{}")[reply.thread] || 0;
  const reply = {
    id: "w1",
    n: 999,
    at: 2,
    kind: "wolt",
    wolt: "alpha",
    text: "an answer",
    thread: landIn || answered("opens a chat").id,
  };
  state.messages = [...state.messages, reply];
  await act(async () => window.dispatchEvent(new Event("room:refresh")));
  await wait(150);
  assert.match(host.textContent, /an answer/);
  assert.ok(read() < 999, "arrived behind the closed drawer: still unread");
  await from("embed-shown");
  await wait(150);
  assert.equal(read(), 999, "read once the drawer shows it");

  // 5. The app got another wolt meanwhile: nothing goes to the old one, and the words wait for the new one.
  keeper = "beta";
  const count = posts.length;
  await send("for whoever keeps this app");
  await wait(150);
  assert.equal(posts.length, count, "not sent to the old wolt, nor into its chat");
  assert.match(host.textContent, /this app's wolt is now beta/);
  assert.match(host.textContent, /for whoever keeps this app/);
  await press([...host.querySelectorAll("button[data-tap]")].find((b) => /tap to send again/.test(b.textContent)));
  await wait(150);
  assert.deepEqual(sent("for whoever keeps this app").who, { beta: "in" });
  assert.equal(sent("for whoever keeps this app").thread, undefined, "a new chat with the new wolt");
  keeper = "alpha";
  await act(async () => root.unmount());
});
