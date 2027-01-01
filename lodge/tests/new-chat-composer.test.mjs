// NewChat.tsx (ToSheet) + Composer + App.tsx + outbox.ts:
// voice notes, pictures and files from the New message screen, for one wolt and for a group.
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
  "HTMLInputElement",
  "HTMLTextAreaElement",
  "Element",
  "Node",
  "NodeList",
  "HTMLCollection",
  "Event",
  "MouseEvent",
  "KeyboardEvent",
  "FocusEvent",
  "CustomEvent",
  "MutationObserver",
  "NodeFilter",
  "DocumentFragment",
]) {
  Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
}
Object.defineProperty(globalThis, "getComputedStyle", {
  value: dom.window.getComputedStyle.bind(dom.window),
  configurable: true,
});
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
delete dom.window.ontouchstart;
globalThis.visualViewport = null;
window.scrollTo = () => {};
Element.prototype.scrollTo = () => {};
Element.prototype.scrollIntoView = () => {};
globalThis.addEventListener = window.addEventListener.bind(window);
globalThis.removeEventListener = window.removeEventListener.bind(window);
globalThis.requestAnimationFrame = (f) => setTimeout(f, 0);
globalThis.cancelAnimationFrame = clearTimeout;
const realSetTimeout = globalThis.setTimeout;
globalThis.setTimeout = (fn, ms, ...args) => {
  const id = realSetTimeout(fn, ms, ...args);
  if ((ms ?? 0) >= 1000) id?.unref?.();
  return id;
};
window.setTimeout = globalThis.setTimeout;
let viewportWidth = 390;
window.matchMedia = (query) => ({
  matches: /min-width:\s*(\d+)/.test(query) ? viewportWidth >= Number(query.match(/min-width:\s*(\d+)/)[1]) : false,
  media: query,
  addEventListener() {},
  removeEventListener() {},
});
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
globalThis.IntersectionObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
URL.createObjectURL ??= () => `blob:mock-${Math.random().toString(36).slice(2, 8)}`;
URL.revokeObjectURL ??= () => {};

// In-memory IndexedDB backing outbox.ts across simulated reloads.
const idbRows = new Map();
globalThis.indexedDB = {
  open() {
    const req = { result: null, onupgradeneeded: null, onsuccess: null, onerror: null };
    const store = {
      put(val) {
        const r = { result: val.cid, onsuccess: null, onerror: null };
        idbRows.set(val.cid, structuredClone(val));
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
      delete(cid) {
        const r = { result: undefined, onsuccess: null, onerror: null };
        idbRows.delete(cid);
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
      getAll() {
        const r = { result: [...idbRows.values()].map((v) => structuredClone(v)), onsuccess: null, onerror: null };
        queueMicrotask(() => r.onsuccess?.());
        return r;
      },
    };
    req.result = {
      createObjectStore: () => store,
      transaction: () => ({ objectStore: () => store }),
    };
    queueMicrotask(() => {
      req.onupgradeneeded?.();
      req.onsuccess?.();
    });
    return req;
  },
};

let clockOffsetMs = 0;
const realDateNow = Date.now.bind(Date);
Date.now = () => realDateNow() + clockOffsetMs;

let rejectMicNext = false;
Object.defineProperty(navigator, "mediaDevices", {
  value: {
    getUserMedia: async () => {
      if (rejectMicNext) {
        rejectMicNext = false;
        throw new Error("Permission denied");
      }
      return { getTracks: () => [{ stop() {} }] };
    },
  },
  configurable: true,
});

class FakeMediaRecorder {
  constructor() {
    this.state = "inactive";
    this.mimeType = "audio/webm";
    this.ondataavailable = null;
    this.onstop = null;
  }
  start() {
    this.state = "recording";
    clockOffsetMs += 1600;
  }
  stop() {
    if (this.state === "inactive") return;
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["recorded-audio"], { type: "audio/webm" }) });
    this.onstop?.();
  }
}
window.MediaRecorder = FakeMediaRecorder;
globalThis.MediaRecorder = FakeMediaRecorder;

const me = "pal@example.com";
const baseWolts = [
  { wolt: "alpha", creature: "raccoon", owner: me },
  { wolt: "beta", creature: "beaver", owner: me },
  { wolt: "gamma", creature: "otter", owner: me },
];

let mockState = makeInitialState();
const uploads = [];
const messagesPosted = [];
let nextUploadStatus = 200;
let uploadGate = null;

function makeInitialState() {
  return {
    title: "lodge",
    me,
    host: me,
    lodge: true,
    members: {
      people: [{ email: me, name: "Pal", color: "#b85c38" }],
      wolts: baseWolts,
    },
    working: {},
    seen: {},
    tabs: [],
    names: {},
    groups: {},
    pages: {},
    reactions: {},
    who: { c1: { alpha: "in" } },
    who_default: "out",
    messages: [{ id: "c1", n: 1, at: 100, kind: "human", email: me, text: "Existing alpha chat" }],
  };
}

globalThis.XMLHttpRequest = class {
  constructor() {
    this.upload = {};
    this.headers = {};
    this.method = "GET";
    this.url = "";
    this.status = 0;
    this.responseText = "";
  }
  open(method, url) {
    this.method = method;
    this.url = url;
  }
  setRequestHeader(k, v) {
    this.headers[k] = v;
  }
  getResponseHeader(k) {
    return k.toLowerCase() === "content-type" ? "application/json" : null;
  }
  send(body) {
    const parsed = new URL(this.url, "https://lodge.example");
    const status = nextUploadStatus;
    nextUploadStatus = 200;
    uploads.push({
      path: parsed.pathname,
      url: this.url,
      params: parsed.searchParams,
      wolts: parsed.searchParams.getAll("wolt"),
      group: parsed.searchParams.get("group"),
      cid: parsed.searchParams.get("cid") || "",
      text: parsed.searchParams.get("text") || "",
      size: body?.size ?? 0,
      status,
    });
    const uploadNum = uploads.length;
    const gate = uploadGate;
    uploadGate = null;
    const finish = () => {
      if (status >= 400) {
        this.status = status;
        this.responseText = JSON.stringify({ error: `Upload rejected (${status})` });
        this.onload?.();
        return;
      }
      this.upload.onload?.();
      const cid = parsed.searchParams.get("cid") || "";
      const isVoice = parsed.pathname === "/api/voice";
      const id = `srv_up_${uploadNum}`;
      const members = parsed.searchParams.getAll("wolt");
      const isGroup = parsed.searchParams.get("group") === "1";
      const created = {
        id,
        cid,
        n: 20 + uploadNum,
        at: 300 + uploadNum,
        kind: "human",
        email: me,
        text: isVoice ? "" : parsed.searchParams.get("text") || "",
        ...(parsed.searchParams.get("thread") ? { thread: parsed.searchParams.get("thread") } : {}),
        ...(isVoice
          ? { audio: "voice.webm", seconds: Number(parsed.searchParams.get("seconds") || "1.5") }
          : {
              files: parsed.searchParams.getAll("name").map((name, i) => ({
                name,
                type: (name.split(".").pop() || "bin").toLowerCase(),
                size: Number(parsed.searchParams.getAll("size")[i] || "0"),
                url: `files/${name}`,
              })),
            }),
      };
      if (!created.thread) {
        if (isGroup) {
          mockState.groups[id] = { gid: id, lead: members[0], members, closed: false };
        } else if (members[0]) {
          mockState.who[id] = { [members[0]]: "in" };
        }
      }
      mockState.messages = [...mockState.messages, created];
      this.status = 200;
      this.responseText = JSON.stringify(created);
      this.onload?.();
    };
    if (gate) gate.then(finish);
    else queueMicrotask(finish);
  }
};

globalThis.fetch = async (input, init = {}) => {
  const url = String(input);
  if (init.method === "POST" && url.startsWith("/api/messages")) {
    const body = JSON.parse(String(init.body || "{}"));
    messagesPosted.push(body);
    const id = `srv_msg_${messagesPosted.length}`;
    const ins = Object.entries(body.who || {})
      .filter(([, st]) => st === "in")
      .map(([w]) => w);
    const created = {
      id,
      cid: body.cid,
      n: 50 + messagesPosted.length,
      at: 400 + messagesPosted.length,
      kind: "human",
      email: me,
      text: body.text,
      ...(body.thread ? { thread: body.thread } : {}),
    };
    if (!body.thread) {
      if (body.group) mockState.groups[id] = { gid: id, lead: ins[0], members: ins, closed: false };
      else if (ins[0]) mockState.who[id] = { [ins[0]]: "in" };
    }
    mockState.messages = [...mockState.messages, created];
    return new Response(JSON.stringify(created), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  if (url.startsWith("/api/state")) {
    const after = Number(new URL(url, "https://lodge.example").searchParams.get("after") || "0");
    return new Response(JSON.stringify({ ...mockState, messages: mockState.messages.filter((m) => m.n > after) }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  return new Response(JSON.stringify({ ok: true }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  plugins: [
    {
      name: "test-dock",
      enforce: "pre",
      resolveId(source, importer) {
        if (source === "./Dock" && importer?.endsWith("/App.tsx")) return "\0test-dock";
      },
      load(id) {
        if (id === "\0test-dock")
          return `import React from 'react';
export default function Dock({ overlays, newChat, chats, thread, composer, ctx }) {
  const cur = chats.find((c) => c.id === thread || c.root.cid === thread);
  return React.createElement(
    'div',
    { 'data-test-dock': '' },
    React.createElement('button', { type: 'button', 'aria-label': 'New chat', onClick: newChat }, 'New'),
    cur?.root?.failed
      ? React.createElement('button', { type: 'button', onClick: () => ctx.retry?.(cur.root.cid || cur.root.id) }, 'tap to send again')
      : null,
    cur ? React.createElement('div', { 'data-dock-chat': cur.id }, composer(cur, true)) : null,
    overlays,
  );
}`;
      },
    },
  ],
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { postChatFiles, postChatVoice } = await vite.ssrLoadModule("/src/room.ts");
const { waiting } = await vite.ssrLoadModule("/src/outbox.ts");
const { ToSheet } = await vite.ssrLoadModule("/src/NewChat.tsx");
const { App } = await vite.ssrLoadModule("/src/App.tsx");

test.after(async () => {
  await vite.close();
  dom.window.close();
});

async function click(el) {
  assert.ok(el, "expected element to click");
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 30));
  });
}

async function typeTextarea(el, value) {
  assert.ok(el, "expected textarea");
  await act(async () => {
    Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, "value").set.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
  });
}

async function attachFiles(input, files) {
  assert.ok(input, "expected file input");
  await act(async () => {
    Object.defineProperty(input, "files", { value: files, configurable: true });
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await new Promise((r) => setTimeout(r, 20));
  });
}

test("postChatFiles and postChatVoice encode group=1 and repeated wolt= in pick order without session or origin", async () => {
  uploads.length = 0;
  await postChatFiles(
    {
      files: [new File(["abc"], "plan.txt", { type: "text/plain" })],
      text: "group notes",
      cid: "cg1",
      group: ["gamma", "alpha"],
      session: "ignored",
      origin: { page: "/wolt/alpha/site/index.html", quote: "ignored" },
    },
    () => {},
  );
  await postChatVoice(
    {
      blob: new Blob(["ogg"], { type: "audio/ogg" }),
      type: "audio/ogg",
      seconds: 4.2,
      peaks: [12, 60],
      cid: "vg1",
      group: ["beta", "gamma", "alpha"],
      session: "ignored",
      origin: { page: "/wolt/beta/site/index.html", quote: "ignored" },
    },
    () => {},
  );
  assert.equal(uploads.length, 2);
  assert.equal(uploads[0].path, "/api/files");
  assert.equal(uploads[0].group, "1");
  assert.deepEqual(uploads[0].wolts, ["gamma", "alpha"]);
  assert.equal(uploads[0].params.get("session"), null);
  assert.equal(uploads[0].params.get("page"), null);
  assert.equal(uploads[0].params.get("quote"), null);

  assert.equal(uploads[1].path, "/api/voice");
  assert.equal(uploads[1].group, "1");
  assert.deepEqual(uploads[1].wolts, ["beta", "gamma", "alpha"]);
  assert.equal(uploads[1].params.get("session"), null);
  assert.equal(uploads[1].params.get("page"), null);
});

test("ToSheet uses Composer without actions or slash menu, guards send/mic before picking, keeps draft across picks, and preserves only/hasChat/Enter", async (t) => {
  const started = [];
  const sentFiles = [];
  const micTargets = [];
  const openedExisting = [];
  const ctx = {
    me,
    person: () => ({ email: me, name: "Pal", color: "#b85c38" }),
    wolts: baseWolts,
    people: [{ email: me, name: "Pal", color: "#b85c38" }],
    seen: {},
    all: [],
    view: () => {},
  };

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(
      React.createElement(ToSheet, {
        ctx,
        wolts: baseWolts,
        working: {},
        hasChat: (w) => w === "alpha",
        onOpen: (w) => openedExisting.push(w),
        onStart: (txt, agents) => started.push({ txt, agents: Object.keys(agents) }),
        onFiles: (files, txt, tgt) => sentFiles.push({ names: files.map((f) => f.name), txt, tgt }),
        onMic: (tgt) => micTargets.push(tgt),
        onClose: () => {},
      }),
    );
    await new Promise((r) => setTimeout(r, 30));
  });
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  // Composer is mounted inside ToSheet with no ⚡ actions button.
  assert.ok(document.querySelector("[data-composer]"), "shared Composer renders in ToSheet");
  assert.equal(document.querySelector('[aria-label="Open actions"]'), null, "⚡ actions button stays off");

  // Before picking a wolt: tapping Talk (mic) sends nothing and prompts clearly.
  const talkBtn = document.querySelector('[aria-label="Talk"]');
  assert.ok(talkBtn);
  assert.equal(talkBtn.getAttribute("aria-disabled"), "true");
  await click(talkBtn);
  assert.equal(micTargets.length, 0);
  assert.match(document.querySelector('[role="status"]')?.textContent || "", /Pick a wolt above first/);

  // Slash commands stay off even when typing /new; typing words + attaching files before picking works and is kept!
  const ta = document.querySelector("[data-composer] textarea");
  await typeTextarea(ta, "/new keep these words");
  assert.equal(document.querySelector('[aria-label="Actions"]'), null, "slash command menu stays off");

  const fileInput = document.querySelector('[data-composer] input[type="file"]');
  await attachFiles(fileInput, [new File(["diagram"], "arch.png", { type: "image/png" })]);
  assert.ok(document.querySelector('[aria-label="Remove arch.png"]'), "attached file preview shows");

  // Tapping Send or pressing Enter before picking sends nothing AND keeps typed words + attached file.
  await click(document.querySelector('[aria-label="Send"]'));
  await act(async () => {
    ta.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    await new Promise((r) => setTimeout(r, 20));
  });
  assert.equal(started.length, 0);
  assert.equal(sentFiles.length, 0);
  assert.equal(ta.value, "/new keep these words");
  assert.ok(document.querySelector('[aria-label="Remove arch.png"]'));

  // Picking alpha shows "Open the chat you have" and keeps typed words & attached file.
  const pickWolt = (name) =>
    [...document.querySelectorAll("button")].find((b) => b.textContent?.includes(name) && b.querySelector("img"));
  await click(pickWolt("alpha"));
  assert.equal(ta.value, "/new keep these words");
  assert.ok(document.querySelector('[aria-label="Remove arch.png"]'));
  const openHaveBtn = [...document.querySelectorAll("button")].find((b) =>
    /Open the chat you have/.test(b.textContent || ""),
  );
  assert.ok(openHaveBtn, "'Open the chat you have' renders for existing DM");
  await click(openHaveBtn);
  assert.deepEqual(openedExisting, ["alpha"]);

  // Changing wolt -> group mode preserves pick order (first leads) AND still keeps typed words & attached file!
  await click(document.querySelector('[aria-label="Not alpha"]'));
  await click(pickWolt("gamma"));
  await click([...document.querySelectorAll("button")].find((b) => /Group/.test(b.textContent || "")));
  // With 1 member in group mode, trying to send prompts for a second wolt and keeps draft.
  await click(document.querySelector('[aria-label="Send"]'));
  assert.equal(sentFiles.length, 0);
  assert.match(document.querySelector('[role="status"]')?.textContent || "", /Pick at least one more wolt/);

  await click(pickWolt("alpha"));
  assert.equal(ta.value, "/new keep these words");
  assert.ok(document.querySelector('[aria-label="Remove arch.png"]'));
  const chips = [...document.querySelectorAll("label span")].filter((s) => s.querySelector('[aria-label^="Not "]'));
  assert.match(chips[0]?.textContent || "", /gamma.*leads/);

  // Desktop Enter sends the attached file + words to the group in exact pick order [gamma, alpha].
  await act(async () => {
    ta.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    await new Promise((r) => setTimeout(r, 25));
  });
  assert.deepEqual(sentFiles, [
    { names: ["arch.png"], txt: "/new keep these words", tgt: { group: ["gamma", "alpha"] } },
  ]);

  // Now box is empty with group [gamma, alpha] still ready -> Talk button triggers onMic({ group: ["gamma", "alpha"] }).
  await click(document.querySelector('[aria-label="Talk"]'));
  assert.deepEqual(micTargets, [{ group: ["gamma", "alpha"] }]);

  // Opening ToSheet with `only="beta"` pre-selects beta, hides + Group, and focuses textarea.
  await act(async () => root.unmount());
  const root2 = createRoot(host);
  await act(async () => {
    root2.render(
      React.createElement(ToSheet, {
        ctx,
        wolts: baseWolts,
        working: {},
        only: "beta",
        onStart: (txt, agents) => started.push({ txt, agents: Object.keys(agents) }),
        onFiles: () => {},
        onMic: () => {},
        onClose: () => {},
      }),
    );
    await new Promise((r) => setTimeout(r, 30));
  });
  t.after(async () => {
    await act(async () => root2.unmount());
  });
  assert.equal(
    [...document.querySelectorAll("button")].find((b) => /Group/.test(b.textContent || "")),
    undefined,
    "Group pill hidden when `only` is set",
  );
  const onlyTa = document.querySelector("[data-composer] textarea");
  assert.equal(document.activeElement, onlyTa, "opening ToSheet with `only` focuses Composer textarea");
});

test("ToSheet in a text-only relay room preserves relay Composer behaviour", async (t) => {
  const prevUrl = location.href;
  history.replaceState(null, "", "/r/1234567890123456789012");
  const viteRelay = await createServer({
    server: { middlewareMode: true, hmr: false, watch: null },
    appType: "custom",
    logLevel: "error",
  });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
    await viteRelay.close();
    history.replaceState(null, "", prevUrl);
  });
  const { ToSheet: RelayToSheet } = await viteRelay.ssrLoadModule("/src/NewChat.tsx");
  const ctx = {
    me,
    person: () => ({ email: me, name: "Pal", color: "#b85c38" }),
    wolts: baseWolts,
    people: [{ email: me, name: "Pal", color: "#b85c38" }],
    seen: {},
    all: [],
    view: () => {},
  };
  await act(async () => {
    root.render(
      React.createElement(RelayToSheet, {
        ctx,
        wolts: baseWolts,
        working: {},
        only: "alpha",
        onStart: () => {},
        onFiles: () => {},
        onMic: () => {},
        onClose: () => {},
      }),
    );
    await new Promise((r) => setTimeout(r, 30));
  });
  assert.equal(document.querySelector('[aria-label="Talk"]'), null, "relay room hides voice mic");
  assert.ok(document.querySelector('[aria-label="Send"]'), "relay room shows Send arrow");
  await click(document.querySelector('[aria-label="Attach"]'));
  assert.match(document.body.textContent || "", /Coming soon/, "relay room paperclip opens Coming soon");
});

test("App sends files from New message (1-wolt & group), preserves failed file + words for retry, and Escape closes ToSheet", async (t) => {
  mockState = makeInitialState();
  uploads.length = 0;
  idbRows.clear();
  history.replaceState(null, "", "/");

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 80));
  });
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });

  // Open ToSheet and close via Escape.
  await click(document.querySelector('[aria-label="New chat"]'));
  assert.ok(document.querySelector('[role="dialog"][aria-label="New message"]'));
  await act(async () => {
    window.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await new Promise((r) => setTimeout(r, 30));
  });
  assert.equal(document.querySelector('[role="dialog"][aria-label="New message"]'), null, "Escape closes ToSheet");

  // 1) One-wolt file upload from New message opens the new chat.
  await click(document.querySelector('[aria-label="New chat"]'));
  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );
  await click(pickInDialog("beta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["hello"], "spec.md", { type: "text/markdown" }),
  ]);
  await typeTextarea(document.querySelector('[role="dialog"] [data-composer] textarea'), "review spec");
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));

  assert.equal(document.querySelector('[role="dialog"][aria-label="New message"]'), null);
  assert.equal(uploads.length, 1);
  assert.equal(uploads[0].path, "/api/files");
  assert.equal(uploads[0].group, null);
  assert.deepEqual(uploads[0].wolts, ["beta"]);
  assert.equal(uploads[0].text, "review spec");
  assert.match(location.hash, /^#c=srv_up_1$/, "sending opens the settled new 1-wolt chat");

  // 2) Group file upload that FAILS first must NOT lose words or files, and tapping retry sends to the same group.
  await click(document.querySelector('[aria-label="Back to the chats"]'));
  await click(document.querySelector('[aria-label="New chat"]'));
  await click([...document.querySelectorAll('[role="dialog"] button')].find((b) => /Group/.test(b.textContent || "")));
  await click(pickInDialog("gamma"));
  await click(pickInDialog("alpha"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["bytes"], "notes.txt", { type: "text/plain" }),
  ]);
  await typeTextarea(document.querySelector('[role="dialog"] [data-composer] textarea'), "important group notes");
  nextUploadStatus = 500;
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));

  assert.equal(uploads.length, 2);
  assert.equal(uploads[1].status, 500);
  assert.equal(uploads[1].group, "1");
  assert.deepEqual(uploads[1].wolts, ["gamma", "alpha"]);
  const failedCid = uploads[1].cid;

  // Words and file card remain visible in the open new chat with "didn't send · tap to send again"!
  assert.match(host.textContent || "", /important group notes/, "failed file send preserves user's words");
  assert.match(host.textContent || "", /notes\.txt/, "failed file send preserves user's attached file");
  const retryBtn = [...host.querySelectorAll("button")].find((b) => /tap to send again/.test(b.textContent || ""));
  assert.ok(retryBtn, "failed file send offers tap to send again");

  await click(retryBtn);
  assert.equal(uploads.length, 3);
  assert.equal(uploads[2].cid, failedCid, "retry reuses exact cid");
  assert.equal(uploads[2].group, "1");
  assert.deepEqual(uploads[2].wolts, ["gamma", "alpha"]);
  assert.equal(uploads[2].text, "important group notes");
  assert.doesNotMatch(host.textContent || "", /tap to send again/);
  assert.match(location.hash, /^#c=srv_up_3$/);
});

test("App records voice notes from New message (1-wolt & group), keeps target in outbox across reload, and retries to the same new chat", async (t) => {
  mockState = makeInitialState();
  uploads.length = 0;
  idbRows.clear();
  history.replaceState(null, "", "/");

  let activeHost = document.createElement("div");
  document.body.append(activeHost);
  let activeRoot = createRoot(activeHost);
  await act(async () => {
    activeRoot.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 80));
  });
  t.after(async () => {
    await act(async () => activeRoot.unmount());
    activeHost.remove();
  });

  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );

  // 1) Record a 1-wolt voice note from New message that fails (400 = non-retried immediate failure, persisted in outbox).
  await click(document.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("beta"));
  await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
  const listening1 = document.querySelector('[role="dialog"][aria-label="Listening"]');
  assert.ok(listening1, "Listening sheet opens over ToSheet");
  nextUploadStatus = 400;
  await click(listening1.querySelector('[aria-label="Send"]'));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });

  assert.equal(uploads.length, 1);
  assert.equal(uploads[0].path, "/api/voice");
  assert.equal(uploads[0].group, null);
  assert.deepEqual(uploads[0].wolts, ["beta"]);
  const dmVoiceCid = uploads[0].cid;
  assert.match(activeHost.textContent || "", /tap to send again/, "failed 1-wolt voice note shows Tap to send again");

  // 2) Go back and record a GROUP voice note [beta, alpha] from New message that also fails.
  await click(document.querySelector('[aria-label="Back to the chats"]'));
  await click(document.querySelector('[aria-label="New chat"]'));
  await click([...document.querySelectorAll('[role="dialog"] button')].find((b) => /Group/.test(b.textContent || "")));
  await click(pickInDialog("beta"));
  await click(pickInDialog("alpha"));
  await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
  const listening2 = document.querySelector('[role="dialog"][aria-label="Listening"]');
  assert.ok(listening2);
  nextUploadStatus = 400;
  await click(listening2.querySelector('[aria-label="Send"]'));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });

  assert.equal(uploads.length, 2);
  assert.equal(uploads[1].path, "/api/voice");
  assert.equal(uploads[1].group, "1");
  assert.deepEqual(uploads[1].wolts, ["beta", "alpha"]);
  const groupVoiceCid = uploads[1].cid;
  assert.equal(location.hash, `#c=${groupVoiceCid}`);

  // Verify outbox.ts persisted BOTH targets (wolt: "beta" and group: ["beta", "alpha"]).
  const queued = await waiting();
  assert.equal(queued.length, 2);
  assert.equal(queued.find((o) => o.cid === dmVoiceCid)?.wolt, "beta");
  assert.deepEqual(queued.find((o) => o.cid === groupVoiceCid)?.group, ["beta", "alpha"]);

  // 3) Simulate a full browser reload at #c=<groupVoiceCid>: unmount App, mount fresh App!
  await act(async () => activeRoot.unmount());
  activeHost.remove();
  activeHost = document.createElement("div");
  document.body.append(activeHost);
  activeRoot = createRoot(activeHost);
  await act(async () => {
    activeRoot.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 90));
  });

  // Group voice note is restored from outbox with "didn't send · tap to send again", and tapping retries to the exact group!
  const retryGroupBtn = [...activeHost.querySelectorAll("button")].find((b) =>
    /tap to send again/.test(b.textContent || ""),
  );
  assert.ok(retryGroupBtn, "reloaded group voice note shows tap to send again");
  await click(retryGroupBtn);
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });
  assert.equal(uploads.length, 3);
  assert.equal(uploads[2].cid, groupVoiceCid);
  assert.equal(uploads[2].group, "1");
  assert.deepEqual(uploads[2].wolts, ["beta", "alpha"]);
  assert.equal(location.hash, "#c=srv_up_3", "reloaded group voice retry opens settled group chat");

  // And navigating to the reloaded 1-wolt voice note and tapping retry sends to beta!
  history.replaceState(null, "", `/#c=${dmVoiceCid}`);
  await act(async () => {
    window.dispatchEvent(new Event("popstate"));
    await new Promise((r) => setTimeout(r, 40));
  });
  const retryDmBtn = [...activeHost.querySelectorAll("button")].find((b) =>
    /tap to send again/.test(b.textContent || ""),
  );
  assert.ok(retryDmBtn, "reloaded 1-wolt voice note shows tap to send again");
  await click(retryDmBtn);
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });
  assert.equal(uploads.length, 4);
  assert.equal(uploads[3].cid, dmVoiceCid);
  assert.equal(uploads[3].group, null);
  assert.deepEqual(uploads[3].wolts, ["beta"]);
  assert.equal(location.hash, "#c=srv_up_4");
  assert.equal((await waiting()).length, 0, "settled retries drop entries from outbox");
});

test("Open new-chat Composer holds second message while first is sending or failed, keeps half-typed words across id settle (phone & dock), and clears notice when settled", async (t) => {
  for (const w of [390, 1280]) {
    viewportWidth = w;
    mockState = makeInitialState();
    uploads.length = 0;
    messagesPosted.length = 0;
    idbRows.clear();
    history.replaceState(null, "", "/");

    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => {
      root.render(React.createElement(App));
      await new Promise((r) => setTimeout(r, 90));
    });
    if (w >= 1100) {
      for (let n = 0; n < 20 && !host.querySelector("[data-test-dock]"); n++) {
        await act(async () => {
          await new Promise((r) => setTimeout(r, 30));
        });
      }
    }

    const pickInDialog = (name) =>
      [...document.querySelectorAll('[role="dialog"] button')].find(
        (b) => b.textContent?.includes(name) && b.querySelector("img"),
      );

    // 1) Start a slow group file upload (held behind uploadGate)
    let releaseUpload;
    uploadGate = new Promise((res) => {
      releaseUpload = res;
    });
    await click(document.querySelector('[aria-label="New chat"]'));
    await click(
      [...document.querySelectorAll('[role="dialog"] button')].find((b) => /Group/.test(b.textContent || "")),
    );
    await click(pickInDialog("beta"));
    await click(pickInDialog("alpha"));
    await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
      new File(["first"], "first.txt", { type: "text/plain" }),
    ]);
    await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));

    assert.equal(uploads.length, 1);
    const tempHash = location.hash;
    assert.match(tempHash, /^#c=f/);
    assert.equal(document.activeElement, host.querySelector("[data-composer] textarea"));

    // While first upload is still sending: Talk (mic) is blocked & explains why
    const chatTalk = host.querySelector('[data-composer] [aria-label="Talk"]');
    assert.ok(chatTalk, `Talk button rendered at width ${w}`);
    assert.equal(chatTalk.getAttribute("aria-disabled"), "true");
    await click(chatTalk);
    assert.equal(document.querySelector('[role="dialog"][aria-label="Listening"]'), null);
    assert.match(
      host.querySelector("[data-composer-wait]")?.textContent || "",
      /Waiting for the first message to finish sending/,
    );

    // Type words AND attach a second file while first upload is in flight; tapping Send keeps both in the box!
    const chatTa = host.querySelector("[data-composer] textarea");
    await typeTextarea(chatTa, "follow-up words");
    await attachFiles(host.querySelector('[data-composer] input[type="file"]'), [
      new File(["second"], "second.txt", { type: "text/plain" }),
    ]);
    await click(host.querySelector('[data-composer] [aria-label="Send"]'));
    assert.equal(messagesPosted.length, 0, "second text must not be posted to temporary cid");
    assert.equal(uploads.length, 1, "second file must not be posted to temporary cid");
    assert.equal(chatTa.value, "follow-up words");
    assert.ok(host.querySelector('[aria-label="Remove second.txt"]'));

    // Keep typing right before the first message lands -> words & attached file MUST survive cid -> real.id!
    await typeTextarea(chatTa, "follow-up words still typing");
    await act(async () => {
      releaseUpload();
      await new Promise((r) => setTimeout(r, 70));
    });
    assert.equal(location.hash, "#c=srv_up_1");
    assert.equal(host.querySelector("[data-composer-wait]"), null, "wait notice clears automatically once settled");
    const settledTa = host.querySelector("[data-composer] textarea");
    assert.equal(settledTa.value, "follow-up words still typing", `typed words preserved across settle at width ${w}`);
    assert.ok(host.querySelector('[aria-label="Remove second.txt"]'), `attached file preserved at width ${w}`);

    // Now tapping Send delivers the preserved words + file to the real settled thread id!
    await click(host.querySelector('[data-composer] [aria-label="Send"]'));
    assert.equal(uploads.length, 2);
    assert.equal(uploads[1].params.get("thread"), "srv_up_1");
    assert.equal(uploads[1].text, "follow-up words still typing");
    assert.equal(document.activeElement, settledTa, "sending files keeps the chat input focused");

    // 2) Failed first voice note: typing under it keeps words in box with failed reason until first note is retried!
    await click(document.querySelector('[aria-label="New chat"]'));
    await click(pickInDialog("gamma"));
    await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
    const rec = document.querySelector('[role="dialog"][aria-label="Listening"]');
    nextUploadStatus = 400;
    await click(rec.querySelector('[aria-label="Send"]'));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 40));
    });

    const failedTa = host.querySelector("[data-composer] textarea");
    await typeTextarea(failedTa, "after failed voice");
    await click(host.querySelector('[data-composer] [aria-label="Send"]'));
    assert.equal(messagesPosted.length, 0);
    assert.equal(failedTa.value, "after failed voice");
    assert.match(host.querySelector("[data-composer-wait]")?.textContent || "", /First message didn't send/);

    const retryVoice = [...host.querySelectorAll("button")].find((b) => /tap to send again/.test(b.textContent || ""));
    await click(retryVoice);
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    assert.equal(host.querySelector("[data-composer-wait]"), null, "failed notice clears once retry lands");
    const afterRetryTa = host.querySelector("[data-composer] textarea");
    assert.equal(afterRetryTa.value, "after failed voice");
    await click(host.querySelector('[data-composer] [aria-label="Send"]'));
    assert.equal(messagesPosted.length, 1);
    assert.equal(messagesPosted[0].thread, "srv_up_4");
    assert.equal(messagesPosted[0].text, "after failed voice");

    await act(async () => root.unmount());
    host.remove();
  }
  viewportWidth = 390;
  t.after(() => {
    viewportWidth = 390;
  });
});

test("Desktop: open chat id settling mid-recording in New message keeps the picked wolt target, and poll-before-settle never remounts Composer", async (t) => {
  viewportWidth = 1280;
  mockState = makeInitialState();
  uploads.length = 0;
  messagesPosted.length = 0;
  idbRows.clear();
  history.replaceState(null, "", "/");

  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  t.after(async () => {
    viewportWidth = 390;
    await act(async () => root.unmount());
    host.remove();
  });

  await act(async () => {
    root.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 90));
  });
  for (let n = 0; n < 20 && !host.querySelector("[data-test-dock]"); n++) {
    await act(async () => {
      await new Promise((r) => setTimeout(r, 30));
    });
  }

  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );

  // 1) Start a slow upload to beta (held behind uploadGate)
  let releaseBetaUpload;
  uploadGate = new Promise((res) => {
    releaseBetaUpload = res;
  });
  await click(document.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("beta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["slow"], "slow.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  assert.equal(uploads.length, 1);
  assert.deepEqual(uploads[0].wolts, ["beta"]);

  // While beta's upload is still in flight, open New message, pick gamma, and start recording!
  await click(document.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("gamma"));
  await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
  const listening = document.querySelector('[role="dialog"][aria-label="Listening"]');
  assert.ok(listening, "Listening opens for gamma while beta's upload is in flight");

  // Beta's upload finishes NOW (changing open chat `thread` from temp cid to srv_up_1 while recording!)
  await act(async () => {
    releaseBetaUpload();
    await new Promise((r) => setTimeout(r, 60));
  });
  assert.equal(location.hash, "#c=srv_up_1");

  // Finish & send the voice note -> MUST open a new chat with gamma (no thread), NOT land inside beta's srv_up_1!
  await click(listening.querySelector('[aria-label="Send"]'));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 60));
  });
  assert.equal(uploads.length, 2);
  assert.equal(uploads[1].path, "/api/voice");
  assert.equal(uploads[1].params.get("thread"), null, "voice note must start a new chat, not reply to beta's chat");
  assert.deepEqual(uploads[1].wolts, ["gamma"], "voice note must go to gamma, the wolt picked in New message");
  assert.equal(location.hash, "#c=srv_up_2");

  // 2) Poll-before-settle order: /api/state delivers settled root BEFORE upload HTTP response resolves -> textarea DOM node & focus stay intact!
  let releaseSlowResp;
  uploadGate = new Promise((res) => {
    releaseSlowResp = res;
  });
  await click(document.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("alpha"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["poll"], "poll.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  assert.equal(uploads.length, 3);
  const pollCid = uploads[2].cid;

  const taBeforePoll = host.querySelector("[data-composer] textarea");
  taBeforePoll.focus();
  await typeTextarea(taBeforePoll, "typing during poll");
  assert.equal(document.activeElement, taBeforePoll);

  // Server commits the message and /api/state poll brings it BEFORE XHR finishes!
  mockState.who.srv_poll_early = { alpha: "in" };
  mockState.messages = [
    ...mockState.messages,
    {
      id: "srv_poll_early",
      cid: pollCid,
      n: 99,
      at: 999,
      kind: "human",
      email: me,
      text: "",
      files: [{ name: "poll.txt", type: "txt", size: 4, url: "files/poll.txt" }],
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
    await new Promise((r) => setTimeout(r, 70));
  });

  const taAfterPoll = host.querySelector("[data-composer] textarea");
  assert.equal(taAfterPoll, taBeforePoll, "poll arriving before upload response never remounts Composer textarea");
  assert.equal(document.activeElement, taBeforePoll, "focus stays inside textarea when poll settles chat id first");
  assert.equal(taAfterPoll.value, "typing during poll");

  await act(async () => {
    releaseSlowResp();
    await new Promise((r) => setTimeout(r, 50));
  });
});

test("Refused mic shows alert on phone and desktop dock, and clears banner + stale target when wolt changes or sheet sends/closes", async (t) => {
  for (const w of [390, 1280]) {
    viewportWidth = w;
    mockState = makeInitialState();
    uploads.length = 0;
    messagesPosted.length = 0;
    idbRows.clear();
    history.replaceState(null, "", "/");

    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    await act(async () => {
      root.render(React.createElement(App));
      await new Promise((r) => setTimeout(r, 90));
    });
    if (w >= 1100) {
      for (let n = 0; n < 20 && !host.querySelector("[data-test-dock]"); n++) {
        await act(async () => {
          await new Promise((r) => setTimeout(r, 30));
        });
      }
    }

    const pickInDialog = (name) =>
      [...document.querySelectorAll('[role="dialog"] button')].find(
        (b) => b.textContent?.includes(name) && b.querySelector("img"),
      );

    // 1) Refuse mic on alpha -> alert appears on BOTH phone (390) and desktop dock (1280)
    await click(document.querySelector('[aria-label="New chat"]'));
    await click(pickInDialog("alpha"));
    rejectMicNext = true;
    await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
    assert.match(
      document.querySelector('[role="alert"]')?.textContent || "",
      /mic isn't allowed right now/,
      `refused-mic alert visible at width ${w}`,
    );

    // Changing picked wolt from alpha -> beta clears the banner and its stale alpha target!
    await click(document.querySelector('[role="dialog"] [aria-label="Not alpha"]'));
    assert.equal(document.querySelector('[role="alert"]'), null, "unpicking wolt clears refused-mic banner");
    await click(pickInDialog("beta"));

    // Refuse once on beta, then tap "Ask again" while beta is still shown -> goes to beta (never alpha)
    rejectMicNext = true;
    await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
    const askAgain = [...document.querySelectorAll('[role="alert"] button')].find((b) =>
      /Ask again/.test(b.textContent || ""),
    );
    assert.ok(askAgain);
    await click(askAgain);
    const rec = document.querySelector('[role="dialog"][aria-label="Listening"]');
    assert.ok(rec);
    await click(rec.querySelector('[aria-label="Send"]'));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 40));
    });
    assert.equal(uploads.length, 1);
    assert.deepEqual(uploads[0].wolts, ["beta"], "Ask again sends to current wolt beta, never old pick alpha");

    // 2) Refuse mic on gamma, then send text instead -> banner & target clear so no stale banner lingers in new chat!
    await click(document.querySelector('[aria-label="New chat"]'));
    await click(pickInDialog("gamma"));
    rejectMicNext = true;
    await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
    assert.ok(document.querySelector('[role="alert"]'));
    await typeTextarea(document.querySelector('[role="dialog"] [data-composer] textarea'), "send text instead");
    await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
    assert.equal(document.querySelector('[role="alert"]'), null, "sending from ToSheet clears refused-mic banner");

    // 3) Refuse mic on alpha, then close ToSheet via Escape -> banner & target clear!
    await click(document.querySelector('[aria-label="New chat"]'));
    await click(pickInDialog("alpha"));
    rejectMicNext = true;
    await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
    assert.ok(document.querySelector('[role="alert"]'));
    await act(async () => {
      window.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      await new Promise((r) => setTimeout(r, 30));
    });
    assert.equal(document.querySelector('[role="dialog"][aria-label="New message"]'), null);
    assert.equal(document.querySelector('[role="alert"]'), null, "closing ToSheet clears refused-mic banner");

    await act(async () => root.unmount());
    host.remove();
  }
  viewportWidth = 390;
  t.after(() => {
    viewportWidth = 390;
  });
});
