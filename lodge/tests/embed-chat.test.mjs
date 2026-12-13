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

const jsonRes = (d) =>
  new Response(JSON.stringify(d), { status: 200, headers: { "Content-Type": "application/json" } });

globalThis.fetch = async (input, init = {}) => {
  const url = String(input);
  if (init.method === "POST") {
    const body = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
    posts.push({ url, body });
    if (url.startsWith("/api/messages")) {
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
  await click(host.querySelector('[title="Back to session stream"]'));
  assert.equal(
    parentMsgs.filter((m) => m.msg.type === "embed-ready").length,
    1,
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
  assert.equal(posts.length, 1, "picking New session in draft does not spawn before send");
  assert.match(host.textContent, /\+ new session/);

  const box2 = host.querySelector("[data-composer] textarea");
  await typeIn(box2, "Start fresh session");
  await click(host.querySelector('[aria-label="Send"]'));
  assert.equal(posts.length, 2);
  assert.equal(posts[1].body.session, "new");
  assert.deepEqual(posts[1].body.origin, { page: "/wolt/alpha/site/next.html", quote: "Next quote" });
});
