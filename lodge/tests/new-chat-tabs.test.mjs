// Real Dock.tsx + App.tsx regression tests for the three post-#823 tab and draft bugs.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import { asParams } from "./upload-head.mjs";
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
  "PointerEvent",
  "KeyboardEvent",
  "FocusEvent",
  "CustomEvent",
  "MutationObserver",
  "NodeFilter",
  "DocumentFragment",
  "DOMParser",
  "SVGElement",
]) {
  if (dom.window[key]) {
    Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
  }
}
if (!globalThis.PointerEvent) {
  globalThis.PointerEvent = dom.window.MouseEvent;
  window.PointerEvent = dom.window.MouseEvent;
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
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.releasePointerCapture ??= () => {};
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

let viewportWidth = 1400;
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

let clockOffsetMs = 0;
const realDateNow = Date.now.bind(Date);
Date.now = () => realDateNow() + clockOffsetMs;

Object.defineProperty(navigator, "mediaDevices", {
  value: {
    getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }),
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

const me = "pal@example.com";
const roomId = (n) => n.toString(16).padStart(32, "0");
const woltNames = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"];
const baseWolts = woltNames.map((wolt, i) => ({
  wolt,
  creature: ["raccoon", "beaver", "otter"][i % 3],
  owner: me,
}));

let mockState;
let uploads = [];
let nextUploadStatus = 200;
let uploadGate = null;
let stateGate = null;
let page2Gate = null;
let skipServerCommitCount = 0;
let seq = 10;

function resetMockState(chatCount = 2) {
  seq = 10;
  uploads = [];
  nextUploadStatus = 200;
  uploadGate = null;
  stateGate = null;
  page2Gate = null;
  skipServerCommitCount = 0;
  idbRows.clear();
  localStorage.clear();
  const who = {};
  const messages = [];
  for (let i = 1; i <= chatCount; i++) {
    const id = roomId(i);
    const w = woltNames[i - 1];
    who[id] = { [w]: "in" };
    messages.push({ id, n: i, at: 100 + i, kind: "human", email: me, text: `Chat with ${w}` });
  }
  mockState = {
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
    who,
    who_default: "out",
    messages,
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
    const sent = asParams(body); // what the upload says about itself, read from its body
    const status = nextUploadStatus;
    nextUploadStatus = 200;
    const gate = uploadGate;
    uploadGate = null;
    const entry = {
      path: parsed.pathname,
      cid: sent.get("cid") || "",
      wolts: sent.getAll("wolt"),
      group: sent.get("group"),
      text: sent.get("text") || "",
      size: body?.size ?? 0,
      status,
    };
    uploads.push(entry);
    const finish = () => {
      if (skipServerCommitCount > 0) {
        skipServerCommitCount--;
        return;
      }
      if (status >= 400) {
        this.status = status;
        this.responseText = JSON.stringify({ error: `Upload failed (${status})` });
        this.onload?.();
        return;
      }
      this.upload.onload?.();
      const id = roomId(++seq);
      const members = entry.wolts;
      const isGroup = entry.group === "1";
      const created = {
        id,
        cid: entry.cid,
        n: seq,
        at: 300 + seq,
        kind: "human",
        email: me,
        text: entry.text,
        ...(sent.get("thread") ? { thread: sent.get("thread") } : {}),
        files: sent.getAll("name").map((name, i) => ({
          name,
          type: (name.split(".").pop() || "bin").toLowerCase(),
          size: Number(sent.getAll("size")[i] || "0"),
          url: `files/${name}`,
        })),
      };
      if (!created.thread) {
        if (isGroup) mockState.groups[id] = { gid: id, lead: members[0], members, closed: false };
        else if (members[0]) mockState.who[id] = { [members[0]]: "in" };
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
    const id = roomId(++seq);
    const ins = Object.entries(body.who || {})
      .filter(([, st]) => st === "in")
      .map(([w]) => w);
    const created = {
      id,
      cid: body.cid,
      n: seq,
      at: 400 + seq,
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
    if (after === 0 && stateGate) {
      const g = stateGate;
      stateGate = null;
      await g;
    } else if (after > 0 && page2Gate) {
      const g = page2Gate;
      page2Gate = null;
      await g;
    }
    return new Response(
      JSON.stringify({ ...mockState, messages: mockState.messages.filter((m) => m.n > after).slice(0, 500) }),
      {
        status: 200,
        headers: { "Content-Type": "application/json" },
      },
    );
  }
  if (url.startsWith("/api/wolves")) {
    return new Response(JSON.stringify({ tz: "UTC", crons: [], fires: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  if (url.startsWith("/api/apps")) {
    return new Response(JSON.stringify({ apps: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  if (url.startsWith("/api/sessions")) {
    return new Response(JSON.stringify({ sessions: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  if (url.startsWith("/api/harnesses")) {
    return new Response(JSON.stringify({ harnesses: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }
  if (url.startsWith("/api/wolt/memory")) {
    return new Response(JSON.stringify({ identity: "", context: "", learnings: "", archive: [] }), {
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
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
// Preload lazy Dock.tsx so real Dockview mounts synchronously without sleeps.
await vite.ssrLoadModule("/src/Dock.tsx");
const { App } = await vite.ssrLoadModule("/src/App.tsx");

test.after(async () => {
  await vite.close();
  dom.window.close();
});

async function mountApp() {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => {
    root.render(React.createElement(App));
    await new Promise((r) => setTimeout(r, 90));
  });
  return {
    host,
    async unmount() {
      await act(async () => root.unmount());
      host.remove();
    },
  };
}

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

function savedThreads() {
  const saved = JSON.parse(localStorage.getItem("lodge-dock-layout") || "null");
  if (!saved?.panels) return [];
  return Object.values(saved.panels)
    .map((p) => p?.params?.thread)
    .filter(Boolean);
}

test("1. Real Dock closes reloaded temporary-id tabs (unsent draft or unarrived first send) while keeping in-flight first sends and missing room-id tabs", async (t) => {
  viewportWidth = 1400;
  resetMockState(3);
  history.replaceState(null, "", "/");

  let app = await mountApp();
  t.after(async () => {
    await app.unmount();
  });
  assert.ok(app.host.querySelector(".lodge-dock"), "mounted real Dock");

  // Open chat 3 (gamma, 32-hex roomId(3)) so it is saved in dock layout; we will remove it from server before reload.
  // On #840, non-live chats sit in the Recent fold, which starts closed.
  await click(app.host.querySelector('section[aria-label="Recent"] button[aria-expanded="false"]'));
  const gammaRow = [...app.host.querySelectorAll("button,[role='button']")].find((el) =>
    el.textContent?.includes("Chat with gamma"),
  );
  await click(gammaRow);
  assert.ok(savedThreads().includes(roomId(3)));

  // Start an in-flight first send to delta (never finishes before reload) AND an unsent draft chat with epsilon.
  let releaseNever;
  uploadGate = new Promise((res) => {
    releaseNever = res;
  });
  await click(app.host.querySelector('[aria-label="New chat"]'));
  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );
  await click(pickInDialog("delta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["inflight"], "inflight.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const inFlightCid = uploads[0].cid;

  // While delta's first send is still on its way, its tab MUST stay open!
  assert.ok(savedThreads().includes(inFlightCid), "chat whose first send is still on its way keeps its tab");
  assert.doesNotMatch(app.host.textContent || "", /This chat is gone\./);

  // Also open an unsent draft chat with epsilon via Wolts -> epsilon card -> Message.
  await click(app.host.querySelector('[aria-label="Wolts"]'));
  const epsilonCardBtn = [...app.host.querySelectorAll("button")].find((b) => b.textContent?.includes("epsilon"));
  await click(epsilonCardBtn);
  const msgEpsilonBtn = [...document.querySelectorAll("button")].find((b) =>
    /^(Message|New chat|Start a chat)$/.test((b.textContent || "").trim()),
  );
  await click(msgEpsilonBtn);
  const beforeReloadThreads = savedThreads();
  const draftCid = beforeReloadThreads.find((id) => id.startsWith("t"));
  assert.ok(draftCid, `unsent draft chat opened a temporary-id tab (got ${JSON.stringify(beforeReloadThreads)})`);

  // Also record a failed voice note to zeta (persisted in outbox + saved as a real Dock tab before reload).
  await click(app.host.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("zeta"));
  await click(document.querySelector('[role="dialog"] [aria-label="Talk"]'));
  const listening = document.querySelector('[role="dialog"][aria-label="Listening"]');
  assert.ok(listening, "Listening dialog opened");
  nextUploadStatus = 400;
  await click(listening.querySelector('[aria-label="Send"]'));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 40));
  });
  const outboxCid = uploads.at(-1).cid;
  assert.ok(savedThreads().includes(outboxCid), "failed voice note opened a Dock tab before reload");

  // Simulate reload: drop roomId(3) from server state to prove missing 32-hex room ids do NOT auto-close,
  // outbox voice notes keep their tab, while dead temporary-id tabs (inFlightCid and draftCid) close automatically.
  skipServerCommitCount = 1;
  releaseNever();
  await app.unmount();
  delete mockState.who[roomId(3)];
  mockState.messages = mockState.messages.filter((m) => m.id !== roomId(3));

  app = await mountApp();
  assert.ok(app.host.querySelector(".lodge-dock"), "mounted real Dock after reload");

  const afterReloadThreads = savedThreads();
  assert.equal(
    afterReloadThreads.includes(inFlightCid),
    false,
    `reloaded tab for unarrived first send closes automatically (got ${JSON.stringify(afterReloadThreads)})`,
  );
  assert.equal(
    afterReloadThreads.includes(draftCid),
    false,
    `reloaded tab for unsent draft chat closes automatically (got ${JSON.stringify(afterReloadThreads)})`,
  );
  assert.ok(afterReloadThreads.includes(outboxCid), "reloaded voice note in outbox keeps its Dock tab");
  assert.ok(afterReloadThreads.includes(roomId(2)), "existing room chat tab stays open");
  assert.ok(afterReloadThreads.includes(roomId(3)), "missing 32-hex room id tab does not auto-close");
});

test("2. Real Dock updates `recent` when a temporary tab id settles, so the 6-tab limit evicts the oldest tab instead of the new chat", async (t) => {
  viewportWidth = 1400;
  resetMockState(5);
  history.replaceState(null, "", `/#c=${roomId(1)}`);

  const app = await mountApp();
  t.after(async () => {
    await app.unmount();
  });
  assert.ok(app.host.querySelector(".lodge-dock"), "mounted real Dock");

  // Open chats 1..5 in order from DeskList (inside the Recent fold, which starts closed on #840) so `recent` records [c1, c2, c3, c4, c5].
  await click(app.host.querySelector('section[aria-label="Recent"] button[aria-expanded="false"]'));
  const openFromList = async (wolt) => {
    const row = [...app.host.querySelectorAll("button,[role='button']")].find((el) =>
      el.textContent?.includes(`Chat with ${wolt}`),
    );
    assert.ok(row, `DeskList row for ${wolt}`);
    await click(row);
  };
  for (const w of ["alpha", "beta", "gamma", "delta", "epsilon"]) {
    await openFromList(w);
  }
  assert.equal(savedThreads().length, 5);

  // Start chat #6 (zeta) with an in-flight upload so it opens under temporary cid, then settles to roomId(11).
  let releaseZeta;
  uploadGate = new Promise((res) => {
    releaseZeta = res;
  });
  await click(app.host.querySelector('[aria-label="New chat"]'));
  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );
  await click(pickInDialog("zeta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["zeta"], "zeta.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const zetaTempCid = uploads[0].cid;
  assert.ok(savedThreads().includes(zetaTempCid));

  await act(async () => {
    releaseZeta();
    await new Promise((r) => setTimeout(r, 70));
  });
  const zetaSettledId = roomId(11);
  assert.ok(
    savedThreads().includes(zetaSettledId),
    `zeta tab updated its thread param to settled room id (got ${JSON.stringify(savedThreads())})`,
  );
  assert.equal(savedThreads().length, 6);

  // Switch back to epsilon (tab #5) so zeta is neither activePanel nor chatNow, then start a 7th chat with eta!
  await openFromList("epsilon");
  await click(app.host.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("eta"));
  await typeTextarea(document.querySelector('[role="dialog"] [data-composer] textarea'), "hello eta");
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  await act(async () => {
    await new Promise((r) => setTimeout(r, 60));
  });

  const threadsAtCap = savedThreads();
  assert.equal(threadsAtCap.length, 6, "chat tabs stay capped at 6");
  assert.ok(
    threadsAtCap.includes(zetaSettledId),
    "newly settled zeta chat must NOT be evicted first at the 6-tab limit",
  );
  assert.equal(threadsAtCap.includes(roomId(1)), false, "oldest visited chat (alpha) is evicted instead");
});

test("3. App settle() moves half-typed draft words and files when upload answer fails after a poll already brought the message", async (t) => {
  viewportWidth = 390;
  resetMockState(1);
  history.replaceState(null, "", "/");

  const app = await mountApp();
  t.after(async () => {
    viewportWidth = 1400;
    await app.unmount();
  });

  // Start a slow file upload to beta from New message, held behind uploadGate.
  let releaseBeta;
  uploadGate = new Promise((res) => {
    releaseBeta = res;
  });
  nextUploadStatus = 502;
  await click(app.host.querySelector('[aria-label="New chat"]'));
  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );
  await click(pickInDialog("beta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["first"], "first.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const betaCid = uploads[0].cid;

  // Type half-typed words (and attach a second file) under the temporary cid, then go back to the chat list (unmounting Composer!).
  const ta = app.host.querySelector("[data-composer] textarea");
  await typeTextarea(ta, "half-typed follow-up");
  await attachFiles(app.host.querySelector('[data-composer] input[type="file"]'), [
    new File(["second"], "second.txt", { type: "text/plain" }),
  ]);
  await click(app.host.querySelector('[aria-label="Back to the chats"]'));
  assert.equal(app.host.querySelector("[data-composer]"), null, "Composer unmounted on chat list");

  // Server actually committed the upload and a poll brings it while user is on the chat list!
  const polledId = roomId(77);
  mockState.who[polledId] = { beta: "in" };
  mockState.messages = [
    ...mockState.messages,
    {
      id: polledId,
      cid: betaCid,
      n: 77,
      at: 777,
      kind: "human",
      email: me,
      text: "",
      files: [{ name: "first.txt", type: "txt", size: 5, url: "files/first.txt" }],
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
    await new Promise((r) => setTimeout(r, 60));
  });

  // Now the upload XHR finishes with HTTP 502! settle() sees !r.ok + polled message already in msgsNow.
  await act(async () => {
    releaseBeta();
    await new Promise((r) => setTimeout(r, 60));
  });

  // Reopen beta's settled chat -> half-typed words and attached file must have moved from betaCid to polledId!
  history.replaceState(null, "", `/#c=${polledId}`);
  await act(async () => {
    window.dispatchEvent(new Event("popstate"));
    await new Promise((r) => setTimeout(r, 40));
  });
  const reopenedTa = app.host.querySelector("[data-composer] textarea");
  assert.ok(reopenedTa, "Composer mounted for settled chat");
  assert.equal(
    reopenedTa.value,
    "half-typed follow-up",
    "half-typed words moved to settled id on failed upload answer",
  );
  assert.ok(
    app.host.querySelector('[aria-label="Remove second.txt"]'),
    "attached file moved to settled id on failed upload answer",
  );

  // Also verify #840 parent-chat rule on a polled reply: when a new-chat send lands as a reply (`thread: roomId(1)`)
  // and its upload answer fails, settle() moves the draft and active thread to `home = landed.thread || landed.id`.
  await click(app.host.querySelector('[aria-label="Back to the chats"]'));
  let releaseAlphaReply;
  uploadGate = new Promise((res) => {
    releaseAlphaReply = res;
  });
  nextUploadStatus = 502;
  await click(app.host.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("alpha"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["reply"], "reply.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const alphaReplyCid = uploads.at(-1).cid;
  await typeTextarea(app.host.querySelector("[data-composer] textarea"), "follow-up for parent chat");
  await click(app.host.querySelector('[aria-label="Back to the chats"]'));

  const replyMsgId = roomId(78);
  mockState.messages = [
    ...mockState.messages,
    {
      id: replyMsgId,
      cid: alphaReplyCid,
      thread: roomId(1),
      n: 78,
      at: 778,
      kind: "human",
      email: me,
      text: "",
      files: [{ name: "reply.txt", type: "txt", size: 5, url: "files/reply.txt" }],
    },
  ];
  await act(async () => {
    window.dispatchEvent(new Event("room:refresh"));
    await new Promise((r) => setTimeout(r, 60));
  });
  await act(async () => {
    releaseAlphaReply();
    await new Promise((r) => setTimeout(r, 60));
  });
  history.replaceState(null, "", `/#c=${roomId(1)}`);
  await act(async () => {
    window.dispatchEvent(new Event("popstate"));
    await new Promise((r) => setTimeout(r, 40));
  });
  assert.equal(
    app.host.querySelector("[data-composer] textarea")?.value,
    "follow-up for parent chat",
    "polled reply moves half-typed words to parent chat (landed.thread)",
  );
});

test("4. Real Dock holds temporary-tab close while showing cached snapshot or paging >500 messages, never snapshots `more`, and settles/prunes once the last page arrives", async (t) => {
  viewportWidth = 1400;
  resetMockState(2);
  history.replaceState(null, "", "/");

  let app = await mountApp();
  t.after(async () => {
    await app.unmount();
  });
  // Let room.ts write `lodge-snapshot` (800ms debounce) BEFORE starting the new chats.
  await act(async () => {
    await new Promise((r) => setTimeout(r, 900));
  });
  assert.ok(localStorage.getItem("lodge-snapshot"), "initial lodge-snapshot saved");

  // Start two in-flight new-chat sends (delta lands on server past message #500; epsilon never lands).
  let releaseDelta;
  uploadGate = new Promise((res) => {
    releaseDelta = res;
  });
  const pickInDialog = (name) =>
    [...document.querySelectorAll('[role="dialog"] button')].find(
      (b) => b.textContent?.includes(name) && b.querySelector("img"),
    );
  await click(app.host.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("delta"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["landed"], "landed.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const landedCid = uploads.at(-1).cid;

  let releaseEpsilon;
  uploadGate = new Promise((res) => {
    releaseEpsilon = res;
  });
  await click(app.host.querySelector('[aria-label="New chat"]'));
  await click(pickInDialog("epsilon"));
  await attachFiles(document.querySelector('[role="dialog"] [data-composer] input[type="file"]'), [
    new File(["lost"], "lost.txt", { type: "text/plain" }),
  ]);
  await click(document.querySelector('[role="dialog"] [aria-label="Send"]'));
  const deadCid = uploads.at(-1).cid;
  assert.ok(savedThreads().includes(landedCid) && savedThreads().includes(deadCid));

  // Unmount before answers return (simulating reload); server has 600 older messages + delta's chat on page 2.
  skipServerCommitCount = 2;
  releaseDelta();
  releaseEpsilon();
  await app.unmount();

  for (let i = 0; i < 600; i++) {
    mockState.messages.push({
      id: roomId(1000 + i),
      n: 20 + i,
      at: 200 + i,
      kind: "wolt",
      wolt: "alpha",
      thread: roomId(1),
      text: `older ${i}`,
    });
  }
  const landedRoomId = roomId(9001);
  mockState.who[landedRoomId] = { delta: "in" };
  mockState.messages.push({
    id: landedRoomId,
    cid: landedCid,
    n: 700,
    at: 9001,
    kind: "human",
    email: me,
    text: "landed on page 2",
  });

  // Gate both page 1 (to test `!data.state.cached`) and page 2 (to test `!data.state.more`).
  let releasePage1;
  stateGate = new Promise((res) => {
    releasePage1 = res;
  });
  let releasePage2;
  page2Gate = new Promise((res) => {
    releasePage2 = res;
  });

  app = await mountApp();
  assert.ok(app.host.querySelector(".lodge-dock"), "Dock mounted immediately from cached snapshot");
  assert.ok(savedThreads().includes(landedCid), "cached guard keeps temporary tab before first /api/state answers");

  // Release page 1 (500 older messages -> full page, page 2 still gated). Wait >800ms so snapshot timer runs too.
  await act(async () => {
    releasePage1();
    await new Promise((r) => setTimeout(r, 900));
  });
  assert.ok(
    savedThreads().includes(landedCid),
    `two-page guard keeps temporary tab after page 1 (got ${JSON.stringify(savedThreads())})`,
  );
  const snapMidPaging = JSON.parse(localStorage.getItem("lodge-snapshot") || "{}");
  assert.equal(snapMidPaging.state?.more, undefined, "`more` is never persisted into lodge-snapshot");

  // Release page 2 (<500 messages -> last page): landedCid settles to landedRoomId, while deadCid closes!
  await act(async () => {
    releasePage2();
    await new Promise((r) => setTimeout(r, 120));
  });
  const finalThreads = savedThreads();
  assert.ok(
    finalThreads.includes(landedRoomId),
    `landed chat tab settled to room id after page 2 (got ${JSON.stringify(finalThreads)})`,
  );
  assert.equal(finalThreads.includes(deadCid), false, "unarrived temporary tab closed once last page arrived");
});
