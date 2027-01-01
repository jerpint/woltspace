// Disposable-DOM integration check for /lodge-embed draft, locked Slack thread, and single-pane session stream.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fplans%2Fspec.html&quote=Key%20contract",
});
for (const key of [
  "window",
  "document",
  "navigator",
  "location",
  "history",
  "localStorage",
  "HTMLElement",
  "HTMLTextAreaElement",
  "Element",
  "Node",
  "NodeList",
  "HTMLCollection",
  "Event",
  "MouseEvent",
  "KeyboardEvent",
  "MessageEvent",
  "CustomEvent",
]) {
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
}
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.visualViewport = null;
window.scrollTo = () => {};
Element.prototype.scrollTo = () => {};
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;
window.matchMedia = (query) => ({
  matches: false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
});
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

const me = "pal@example.com";
const ses1 = "alpha-plucky-oak-a1b2c3";
const ses2 = "alpha-quiet-pine-d4e5f6";
const posts = [];

const mockState = {
  title: "lodge",
  me,
  host: me,
  lodge: true,
  members: {
    people: [{ email: me, name: "Pal", color: "#b85c38" }],
    wolts: [{ wolt: "alpha", creature: "raccoon", owner: me }],
  },
  working: {},
  working_in: {},
  seen: {},
  tabs: [],
  names: {},
  groups: {},
  pages: {},
  reactions: {},
  who: { c1: { alpha: "in" } },
  sessions: { c1: ses1 },
  origins: {},
  messages: [
    { id: "c1", n: 1, at: 100, kind: "human", email: me, text: "Hello primary session" },
    { id: "m2", n: 2, at: 105, kind: "wolt", wolt: "alpha", owner: me, thread: "c1", text: "Ready on primary" },
  ],
};

const jsonRes = (d, status = 200) =>
  new Response(JSON.stringify(d), { status, headers: { "Content-Type": "application/json" } });

let rootGate = null;
let failNextPost = false;

globalThis.fetch = async (input, init = {}) => {
  const url = String(input);
  if (init.method === "POST") {
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    posts.push({ url, body });
    if (url.startsWith("/api/messages")) {
      if (failNextPost) {
        failNextPost = false;
        return jsonRes({ error: "Temporary outage" }, 500);
      }
      if (!body.thread && rootGate) {
        await rootGate;
        rootGate = null;
      }
      const created = {
        id: `srv_${posts.length}`,
        cid: body.cid,
        n: 10 + posts.length,
        at: 200 + posts.length,
        kind: "human",
        email: me,
        text: body.text,
        ...(body.thread ? { thread: body.thread } : {}),
        ...(body.origin ? { origin: body.origin } : {}),
        ...(!body.thread ? { session: body.session === "new" ? ses2 : ses1 } : {}),
      };
      if (!body.thread) {
        mockState.who[created.id] = { alpha: "in" };
        mockState.sessions[created.id] = created.session;
        if (body.origin) mockState.origins[created.id] = { page: body.origin.page, preview: body.origin.quote };
      }
      const sysNote = !body.thread
        ? [
            {
              id: `note_${posts.length}`,
              n: 10 + posts.length + 0.1,
              at: 200 + posts.length,
              kind: "wolt",
              wolt: "alpha",
              owner: me,
              thread: created.id,
              text: "",
              meta: { note: "switch", session: created.session },
            },
          ]
        : [];
      mockState.messages = [...mockState.messages, created, ...sysNote];
      return jsonRes(created);
    }
    if (url.startsWith("/api/read")) return jsonRes({ ok: true });
    return jsonRes({ ok: true });
  }
  if (url.startsWith("/api/sessions")) {
    const s = url.includes("earlier=1")
      ? [{ name: ses2, title: "Earlier work", summary: "", at: 50, terminal: "" }]
      : [{ name: ses1, title: "Active work", summary: "", at: 120, terminal: "" }];
    return jsonRes({ sessions: s });
  }
  if (url.startsWith("/api/state")) {
    const after = Number(new URL(url, "https://lodge.example").searchParams.get("after") || "0");
    return jsonRes({ ...mockState, messages: mockState.messages.filter((m) => m.n > after) });
  }
  return jsonRes({});
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { EmbedChat } = await vite.ssrLoadModule("/src/EmbedChat.tsx");

test.after(async () => {
  await vite.close();
  dom.window.close();
});

async function click(el) {
  assert.ok(el, "expected element to click");
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 35));
  });
}

async function typeIn(box, value) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(box, value);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 25));
  });
}

test("EmbedChat pre-selects recent session, emits one-shot embed-ready, ACKs page-quote, rejects non-parent source, and locks session", async (t) => {
  const parentMsgs = [];
  const fakeParent = { postMessage: (msg, origin) => parentMsgs.push({ msg, origin }) };
  const otherSource = { postMessage: () => {} };
  Object.defineProperty(window, "parent", { value: fakeParent, configurable: true });
  t.after(() => {
    Object.defineProperty(window, "parent", { value: window, configurable: true });
  });

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 60));
  });
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  assert.deepEqual(
    parentMsgs.filter((m) => m.msg.type === "embed-ready"),
    [{ msg: { shellphone: 1, type: "embed-ready" }, origin: "https://lodge.example" }],
    "embed-ready fires once on mount",
  );

  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "draft");
  assert.equal(posts.length, 0, "opening draft must not spawn or post before send");
  assert.match(host.textContent, /plans\/spec\.html/);
  assert.match(host.textContent, /Key contract/);
  assert.match(host.textContent, /plucky-oak/);
  assert.ok(host.querySelector('[aria-label="Talk"]'), "voice note mic button is present");
  assert.ok(host.querySelector('[aria-label="Attach"]'), "file attach button is present");

  const box = host.querySelector("[data-composer] textarea");
  assert.ok(box);
  await typeIn(box, "Why this seam?");
  await click(host.querySelector('[aria-label="Send"]'));

  assert.equal(posts.length, 1);
  assert.equal(posts[0].url, "/api/messages");
  assert.deepEqual(posts[0].body.who, { alpha: "in" });
  assert.equal(posts[0].body.session, "recent");
  assert.deepEqual(posts[0].body.origin, { page: "/wolt/alpha/site/plans/spec.html", quote: "Key contract" });

  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.ok(host.querySelector(`[title="Locked to ${ses1}"]`), "session is locked post-send");
  assert.equal(host.querySelector('[title="Choose session for this new thread"]'), null);
  await act(async () => {
    await new Promise((r) => setTimeout(r, 60));
  });
  assert.doesNotMatch(
    host.textContent,
    /\b[01] repl(y|ies)\b/,
    "SessionNote switch notice must not render a false '1 reply' divider when 0 real replies exist",
  );

  // Verify Expand / Compact toggle and Close button post exact same-origin messages
  const expandBtn = host.querySelector('[aria-label="Expand chat"]');
  assert.ok(expandBtn, "Expand chat button is present when framed");
  await click(expandBtn);
  assert.deepEqual(
    parentMsgs.filter((m) => m.msg.type === "embed-expand"),
    [{ msg: { shellphone: 1, type: "embed-expand", expanded: true }, origin: "https://lodge.example" }],
  );
  const compactBtn = host.querySelector('[aria-label="Compact chat"]');
  assert.ok(compactBtn, "Button flips to Compact chat when expanded");
  await click(compactBtn);
  assert.equal(parentMsgs.filter((m) => m.msg.type === "embed-expand").length, 2);
  assert.equal(parentMsgs.filter((m) => m.msg.type === "embed-expand")[1].msg.expanded, false);

  const closeBtn = host.querySelector('[aria-label="Close chat"]');
  assert.ok(closeBtn, "Single EmbedHeader carries Close chat button");
  await click(closeBtn);
  assert.deepEqual(
    parentMsgs.filter((m) => m.msg.type === "embed-close"),
    [{ msg: { shellphone: 1, type: "embed-close" }, origin: "https://lodge.example" }],
  );

  await click(host.querySelector('[title="Back to session stream"]'));
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /Hello primary session/);
  assert.match(host.textContent, /Why this seam\?/);
  assert.match(
    host.textContent,
    /Open thread/,
    "ThreadFooter shows Open thread (not 1 reply) when only SessionNote exists",
  );
  assert.doesNotMatch(host.textContent, /1 reply/);

  // Real wolt reply arrives -> accurate '1 reply' count in stream ThreadFooter and thread divider
  mockState.messages = [
    ...mockState.messages,
    {
      id: "wolt_reply_1",
      n: 40,
      at: 250,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "srv_1",
      text: "Because /lodge-embed isolates CSS while reusing Composer.",
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
    await new Promise((r) => setTimeout(r, 60));
  });
  assert.match(host.textContent, /1 reply/);
  await click(host.querySelector('[aria-label="Open the thread, 1 reply"]'));
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.match(host.textContent, /1 reply/);
  assert.match(host.textContent, /Because \/lodge-embed isolates CSS/);

  // I2: embed-state posts settled thread id & updates URL; embed-ping answers embed-ready
  assert.ok(
    parentMsgs.some((m) => m.msg.type === "embed-state" && m.msg.thread === "srv_1"),
    "embed-state reports settled thread srv_1",
  );
  assert.match(location.search, /thread=srv_1/);
  assert.doesNotMatch(location.search, /quote=/);
  await act(async () => {
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://lodge.example",
        source: fakeParent,
        data: { shellphone: 1, type: "embed-ping" },
      }),
    );
    await new Promise((r) => setTimeout(r, 20));
  });
  assert.equal(parentMsgs.filter((m) => m.msg.type === "embed-ready").length, 2, "embed-ping answers embed-ready");

  // I1: wolt replies in sibling primary chat c1 while user sits in locked thread srv_1 -> sibling notice strip appears
  assert.equal(host.querySelector("[data-sibling-notice]"), null, "no false sibling notice before new sibling reply");
  mockState.messages = [
    ...mockState.messages,
    {
      id: "wolt_elsewhere_1",
      n: 45,
      at: 260,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c1",
      text: "Progress note posted on primary chat route",
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
    await new Promise((r) => setTimeout(r, 60));
  });
  const notice = host.querySelector("[data-sibling-notice]");
  assert.ok(notice, "I1: sibling notice strip renders when wolt replies on another chat of the same session");
  assert.match(notice.textContent, /New reply in plucky-oak/);
  await click(notice);
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /Progress note posted on primary chat route/);
  assert.equal(parentMsgs.filter((m) => m.msg.type === "embed-state").at(-1)?.msg.thread, "");
  assert.doesNotMatch(location.search, /thread=/);

  // Re-opening srv_1 after viewing stream clears the sibling notice
  await click(host.querySelector('[aria-label="Open the thread, 1 reply"]'));
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.equal(host.querySelector("[data-sibling-notice]"), null, "sibling notice clears after viewing stream");

  await click(host.querySelector('[title="Back to session stream"]'));
  assert.equal(
    parentMsgs.filter((m) => m.msg.type === "embed-ready").length,
    2,
    "embed-ready never re-fires when activeSession or latestSes updates",
  );

  await act(async () => {
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://lodge.example",
        source: otherSource,
        data: {
          shellphone: 1,
          type: "page-quote",
          id: "q-rogue",
          wolt: "alpha",
          page: "/wolt/alpha/site/rogue.html",
          quote: "Ignored",
        },
      }),
    );
    await new Promise((r) => setTimeout(r, 20));
  });
  assert.equal(
    host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"),
    "stream",
    "non-parent e.source is rejected when framed",
  );
  assert.equal(parentMsgs.filter((m) => m.msg.type === "page-quote-ack").length, 0);

  await act(async () => {
    window.dispatchEvent(
      new MessageEvent("message", {
        origin: "https://lodge.example",
        source: fakeParent,
        data: {
          shellphone: 1,
          type: "page-quote",
          id: "q-42",
          wolt: "alpha",
          page: "/wolt/alpha/site/next.html",
          quote: "Next quote",
        },
      }),
    );
    await new Promise((r) => setTimeout(r, 30));
  });
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "draft");
  assert.match(host.textContent, /next\.html/);
  assert.match(host.textContent, /Next quote/);
  assert.deepEqual(
    parentMsgs.filter((m) => m.msg.type === "page-quote-ack"),
    [{ msg: { shellphone: 1, type: "page-quote-ack", id: "q-42" }, origin: "https://lodge.example" }],
  );

  await click(host.querySelector('[title="Choose session for this new thread"]'));
  const newBtn = [...document.querySelectorAll("button")].find((b) => /New session/.test(b.textContent));
  assert.ok(newBtn, "SessionSheet offers New session");
  await click(newBtn);
  const msgPostsBeforeNew = posts.filter((p) => p.url.startsWith("/api/messages")).length;
  assert.equal(msgPostsBeforeNew, 1, "picking New session in draft does not spawn before send");
  assert.match(host.textContent, /\+ new session/);

  const box2 = host.querySelector("[data-composer] textarea");
  await typeIn(box2, "Start fresh session");
  await click(host.querySelector('[aria-label="Send"]'));
  const msgPostsAfterNew = posts.filter((p) => p.url.startsWith("/api/messages"));
  assert.equal(msgPostsAfterNew.length, 2);
  assert.equal(msgPostsAfterNew[1].body.session, "new");
  assert.deepEqual(msgPostsAfterNew[1].body.origin, { page: "/wolt/alpha/site/next.html", quote: "Next quote" });
});

test("EmbedChat holds rapid 2nd send until root settles without remounting Composer, retries failed send, and restores ?thread=", async (t) => {
  const openedUrls = [];
  const origOpen = window.open;
  window.open = (u) => {
    openedUrls.push(u);
    return null;
  };
  t.after(() => {
    window.open = origOpen;
  });

  // 1) I3 + K4: Start in draft, hold root POST, send 2nd message + type 3rd draft before 1st settles
  history.replaceState(
    null,
    "",
    "/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fplans%2Fspec.html&quote=Hold%20test",
  );
  let releaseRoot;
  rootGate = new Promise((r) => {
    releaseRoot = r;
  });

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 60));
  });
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  const msgCount0 = posts.filter((p) => p.url.startsWith("/api/messages")).length;
  await typeIn(host.querySelector("[data-composer] textarea"), "First root message");
  await act(async () => {
    host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 25));
  });

  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  // K4: Open in Lodge while unsettled opens "/" instead of /#c=<clientCid>
  await click(host.querySelector('[aria-label="Open in Lodge"]'));
  assert.equal(openedUrls.at(-1), "/");

  const taDuringFlight = host.querySelector("[data-composer] textarea");
  await typeIn(taDuringFlight, "Second message before root settles");
  await act(async () => {
    host.querySelector('[aria-label="Send"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 25));
  });
  // Only the 1st message POST has fired so far; 2nd is waiting on rootGate!
  assert.equal(posts.filter((p) => p.url.startsWith("/api/messages")).length, msgCount0 + 1);

  // Type a 3rd half-typed draft while root is STILL in flight
  await typeIn(taDuringFlight, "Half-typed third message");
  assert.equal(taDuringFlight.value, "Half-typed third message");

  // Release root POST -> both settle, 2nd uses real server thread id, Composer does NOT remount!
  await act(async () => {
    releaseRoot();
    await new Promise((r) => setTimeout(r, 80));
  });
  const msgPosts = posts.filter((p) => p.url.startsWith("/api/messages"));
  assert.equal(msgPosts.length, msgCount0 + 2);
  const settledThreadId = mockState.messages.find((m) => m.text === "First root message")?.id;
  assert.ok(settledThreadId?.startsWith("srv_"));
  assert.equal(
    msgPosts.at(-1).body.thread,
    settledThreadId,
    "I3: 2nd message waited and used settled server thread id",
  );
  assert.equal(
    host.querySelector("[data-composer] textarea"),
    taDuringFlight,
    "I3: settling root threadId never remounts Composer",
  );
  assert.equal(taDuringFlight.value, "Half-typed third message", "I3: half-typed text is preserved across settle");

  // 2) I4: Failed send shows retry button and succeeds on tap
  failNextPost = true;
  await typeIn(taDuringFlight, "Message that fails once");
  await click(host.querySelector('[aria-label="Send"]'));
  assert.match(host.textContent, /Temporary outage/);
  assert.match(host.textContent, /didn't send · tap to send again/);
  const retryBtn = [...host.querySelectorAll("button")].find((b) => /tap to send again/.test(b.textContent));
  assert.ok(retryBtn, "I4: retry button is rendered on failed message");
  await click(retryBtn);
  assert.doesNotMatch(host.textContent, /tap to send again/, "I4: retry clears failed state once resent");

  // 3) I2: Mounting with ?thread=<settledThreadId> restores thread view; missing ?thread= falls back to stream
  await act(async () => root.unmount());
  history.replaceState(
    null,
    "",
    `/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fplans%2Fspec.html&thread=${settledThreadId}`,
  );
  const root2 = createRoot(host);
  await act(async () => {
    root2.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 70));
  });
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.match(host.textContent, /First root message/);
  await act(async () => root2.unmount());

  history.replaceState(
    null,
    "",
    "/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Fplans%2Fspec.html&thread=gone_thread_99",
  );
  const root3 = createRoot(host);
  await act(async () => {
    root3.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 70));
  });
  assert.equal(
    host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"),
    "stream",
    "I2: missing ?thread= falls back cleanly to stream view",
  );
  await act(async () => root3.unmount());

  // Site page Chat pill (no quote, no thread) uses the same newest-1:1-chat rule, ignoring a wolt without chats -> draft
  mockState.members.wolts = [
    { wolt: "alpha", creature: "raccoon", owner: me },
    { wolt: "gamma", creature: "otter", owner: me },
  ];
  mockState.who.c_newer_pine = { alpha: "in" };
  mockState.sessions.c_newer_pine = ses2;
  mockState.messages = [
    ...mockState.messages,
    { id: "c_newer_pine", n: 90, at: 999, kind: "human", email: me, text: "Newest site chat on quiet-pine" },
  ];
  history.replaceState(null, "", "/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Findex.html");
  const root4 = createRoot(host);
  await act(async () => {
    root4.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 70));
  });
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /quiet-pine/);
  assert.match(host.textContent, /Newest site chat on quiet-pine/);
  await act(async () => root4.unmount());

  history.replaceState(null, "", "/lodge-embed?wolt=gamma&page=%2Fwolt%2Fgamma%2Fsite%2Findex.html");
  const root5 = createRoot(host);
  await act(async () => {
    root5.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 70));
  });
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "draft");
  assert.match(host.textContent, /\+ new session/);
  await act(async () => root5.unmount());

  // Auto-opened page-linked newest chat does not persist as tab's ?thread=, and Back to session prefers newest plain chat
  const parentMsgs6 = [];
  const fakeParent6 = { postMessage: (msg) => parentMsgs6.push(msg) };
  Object.defineProperty(window, "parent", { value: fakeParent6, configurable: true });
  t.after(() => {
    Object.defineProperty(window, "parent", { value: window, configurable: true });
  });
  mockState.who.c_older_pine = { alpha: "in" };
  mockState.sessions.c_older_pine = ses2;
  mockState.who.c_page_top = { alpha: "in" };
  mockState.sessions.c_page_top = ses2;
  mockState.origins.c_page_top = { page: "/wolt/alpha/site/index.html", preview: "Auto-open quote" };
  mockState.messages = [
    { id: "c_older_pine", n: 0.2, at: 10, kind: "human", email: me, text: "Oldest plain chat on quiet-pine" },
    {
      id: "r_older_pine",
      n: 0.3,
      at: 15,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_older_pine",
      text: "Oldest plain reply",
    },
    ...mockState.messages,
    {
      id: "r_newer_pine",
      n: 91,
      at: 1005,
      kind: "wolt",
      wolt: "alpha",
      owner: me,
      thread: "c_newer_pine",
      text: "Newest plain reply on quiet-pine",
    },
    { id: "c_page_top", n: 92, at: 1200, kind: "human", email: me, text: "Auto-opened page thread" },
  ];
  history.replaceState(null, "", "/lodge-embed?wolt=alpha&page=%2Fwolt%2Falpha%2Fsite%2Findex.html");
  const root6 = createRoot(host);
  await act(async () => {
    root6.render(React.createElement(EmbedChat));
    await new Promise((r) => setTimeout(r, 70));
  });
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "thread");
  assert.match(host.textContent, /Auto-opened page thread/);
  assert.doesNotMatch(location.search, /thread=/, "auto-opened page thread is not saved as tab thread");
  assert.equal(
    parentMsgs6.filter((m) => m.type === "embed-state").at(-1)?.thread,
    "",
    "embed-state stays empty for an auto-opened page thread until chosen or replied in",
  );

  await click(host.querySelector('[title="Back to session stream"]'));
  assert.equal(host.querySelector("[data-lodge-embed]").getAttribute("data-lodge-embed"), "stream");
  assert.match(host.textContent, /Newest plain reply on quiet-pine/);
  assert.doesNotMatch(host.textContent, /Oldest plain reply/);
  const beforeBackSend = posts.filter((p) => p.url.startsWith("/api/messages")).length;
  await typeIn(host.querySelector("[data-composer] textarea"), "Send into newest plain chat");
  await click(host.querySelector('[aria-label="Send"]'));
  const afterBackSend = posts.filter((p) => p.url.startsWith("/api/messages"));
  assert.equal(afterBackSend.length, beforeBackSend + 1);
  assert.equal(afterBackSend.at(-1).body.thread, "c_newer_pine");
  await act(async () => root6.unmount());
});
