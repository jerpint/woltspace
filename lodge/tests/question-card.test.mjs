// Interactive AskUserQuestion card tests: 1-tap single-select, multi-select, multi-question,
// "Other..." free text, plain-text rendering, idempotent retry, 409 close, and answered/closed history.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", {
  url: "https://lodge.example/",
});
for (const key of [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "HTMLInputElement",
  "Element",
  "Node",
  "Event",
  "MouseEvent",
  "KeyboardEvent",
  "localStorage",
  "location",
  "MutationObserver",
]) {
  Object.defineProperty(globalThis, key, {
    value: dom.window[key],
    configurable: true,
  });
}
globalThis.getComputedStyle = dom.window.getComputedStyle.bind(dom.window);
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.dispatchEvent = dom.window.dispatchEvent.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const { createRoot } = await import("react-dom/client");
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
const { Message } = await vite.ssrLoadModule("/src/Message.tsx");
const { sendQuestionReply } = await vite.ssrLoadModule("/src/room.ts");
await vite.close();

function makeCtx(all, overrides = {}) {
  return {
    me: "owner@example.com",
    all,
    wolts: [{ wolt: "alpha", creature: "raccoon", owner: "owner@example.com" }],
    people: [{ email: "owner@example.com", name: "Owner", color: "#c4531e" }],
    seen: {},
    view: () => {},
    sayIn: () => {},
    person: () => ({ email: "owner@example.com", name: "Owner", color: "#c4531e" }),
    reactions: () => [],
    ...overrides,
  };
}

async function mountMessage(t, m, ctxOverrides = {}) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  const all = ctxOverrides.all || [m];
  const ctx = makeCtx(all, ctxOverrides);
  await act(async () => root.render(React.createElement(Message, { m, ctx })));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
  });
  return host;
}

async function click(el) {
  assert.ok(el, "expected clickable element");
  await act(async () => {
    el.dispatchEvent(new MouseEvent("click", { bubbles: true }));
  });
}

async function setInputValue(input, value) {
  assert.ok(input, "expected input element");
  const setter = Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype, "value")?.set;
  await act(async () => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
}

test("1-tap single-select sends option index (never label), styles Recommended, and renders plain text in phone & desktop layouts", async (t) => {
  for (const rows of [false, true]) {
    const calls = [];
    const m = {
      id: "q1",
      n: 1,
      at: 100,
      kind: "wolt",
      wolt: "alpha",
      owner: "owner@example.com",
      thread: "t1",
      text: "Fallback text that should not duplicate above card",
      question: {
        code: "0123456789abcdef",
        state: "open",
        questions: [
          {
            header: "**Storage**",
            question: "Which store for [sessions](https://evil.example)?",
            options: [
              { label: "SQLite WAL (Recommended)", description: "Single file with **backup**" },
              { label: "JSON files", description: "Legacy `.state/` layout" },
            ],
            multiSelect: false,
          },
        ],
      },
    };
    const host = await mountMessage(t, m, {
      rows,
      answerQuestion: async (thread, reply, cid) => {
        calls.push({ thread, reply, cid });
        return { ok: true };
      },
    });

    assert.equal(host.querySelectorAll("a").length, 0, "markdown links must not render inside QuestionCard");
    assert.ok(!host.textContent.includes("Fallback text that should not duplicate"));
    assert.ok(host.textContent.includes("**Storage**"));
    assert.ok(host.textContent.includes("Which store for [sessions](https://evil.example)?"));

    const opts = [...host.querySelectorAll("[data-option-index]")];
    assert.equal(opts.length, 2);
    assert.notEqual(opts[0].getAttribute("style"), opts[1].getAttribute("style"), "Recommended option stands out");

    await click(opts[1]);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].thread, "t1");
    assert.deepEqual(calls[0].reply, {
      code: "0123456789abcdef",
      answers: [{ picked: [1] }],
    });
    assert.match(calls[0].cid, /^q/);
    assert.equal(host.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "answered");
    assert.match(host.querySelector('[data-option-index="1"]').textContent, /^✓ JSON files/);
    assert.equal(host.querySelector('[data-option-index="0"]').disabled, true);
  }
});

test("single-select Other reveals input and submits trimmed custom text on Enter", async (t) => {
  const calls = [];
  const m = {
    id: "q2",
    n: 2,
    at: 100,
    kind: "wolt",
    wolt: "alpha",
    thread: "t2",
    text: "Fallback",
    question: {
      code: "abcdef0123456789",
      state: "open",
      questions: [
        {
          question: "Pick a voice?",
          options: [{ label: "Sulafat" }, { label: "Kore" }],
        },
      ],
    },
  };
  const host = await mountMessage(t, m, {
    answerQuestion: async (thread, reply) => {
      calls.push({ thread, reply });
      return { ok: true };
    },
  });

  await click(host.querySelector('[data-other-toggle="0"]'));
  const input = host.querySelector('[data-other-input="0"]');
  await setInputValue(input, "  Puck custom  ");
  await act(async () => {
    input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  });

  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].reply, {
    code: "abcdef0123456789",
    answers: [{ picked: [], other: "Puck custom" }],
  });
  assert.equal(host.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "answered");
  assert.equal(host.querySelector('[data-other-answered="0"]')?.textContent, "✓ Other: Puck custom");
});

test("multi-question + multi-select enforces per-question readiness and exclusivity", async (t) => {
  const calls = [];
  const m = {
    id: "q3",
    n: 3,
    at: 100,
    kind: "wolt",
    wolt: "alpha",
    thread: "t3",
    text: "Fallback",
    question: {
      code: "1122334455667788",
      state: "open",
      questions: [
        {
          header: "Mode",
          question: "How should it deploy?",
          options: [{ label: "Nightly" }, { label: "Manual" }],
          multiSelect: false,
        },
        {
          header: "Checks",
          question: "Which checks should run?",
          options: [{ label: "Unit" }, { label: "Fence" }, { label: "Visual" }],
          multiSelect: true,
        },
      ],
    },
  };
  const host = await mountMessage(t, m, {
    answerQuestion: async (thread, reply) => {
      calls.push({ thread, reply });
      return { ok: true };
    },
  });

  const submit = host.querySelector("[data-question-submit]");
  assert.ok(submit.disabled);
  assert.match(submit.textContent, /Send answers \(0\/2\)/);

  const groups = [...host.querySelectorAll("fieldset")];
  assert.equal(groups.length, 2);

  // Pick option 0 in Q1, then switch Q1 to Other (must clear picked so single-select exclusivity holds)
  await click(groups[0].querySelector('[data-option-index="0"]'));
  assert.equal(calls.length, 0, "multi-question single-select must not 1-tap submit early");
  assert.match(submit.textContent, /Send answers \(1\/2\)/);

  await click(groups[0].querySelector('[data-other-toggle="0"]'));
  assert.ok(submit.disabled, "empty Other makes Q1 incomplete until filled");
  await setInputValue(groups[0].querySelector('[data-other-input="0"]'), "After swap");

  // Multi-select Q2: pick index 2 then index 0 (sorted to [0, 2]) + Other
  await click(groups[1].querySelector('[data-option-index="2"]'));
  await click(groups[1].querySelector('[data-option-index="0"]'));
  await click(groups[1].querySelector('[data-other-toggle="1"]'));
  await setInputValue(groups[1].querySelector('[data-other-input="1"]'), "412px shot");

  assert.equal(submit.disabled, false);
  assert.match(submit.textContent, /Send answers \(2\/2\)/);
  await click(submit);

  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].reply, {
    code: "1122334455667788",
    answers: [
      { picked: [], other: "After swap" },
      { picked: [0, 2], other: "412px shot" },
    ],
  });
});

test("transient errors preserve cid and selection for retry, while 409 marks the card closed", async (t) => {
  const cids = [];
  let attempt = 0;
  const m = {
    id: "q4",
    n: 4,
    at: 100,
    kind: "wolt",
    wolt: "alpha",
    thread: "t4",
    text: "Fallback",
    question: {
      code: "99aabbccddeeff00",
      state: "open",
      questions: [
        {
          question: "Continue?",
          options: [{ label: "Yes" }, { label: "No" }],
          multiSelect: true,
        },
      ],
    },
  };
  const host = await mountMessage(t, m, {
    answerQuestion: async (_thread, _reply, cid) => {
      cids.push(cid);
      attempt++;
      if (attempt === 1) return { ok: false, error: "Can't reach the room." };
      return { ok: false, closed: true, error: "That question is no longer open." };
    },
  });

  await click(host.querySelector('[data-option-index="0"]'));
  await click(host.querySelector("[data-question-submit]"));
  assert.equal(host.querySelector('[role="alert"]')?.textContent, "Can't reach the room.");
  assert.equal(host.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "open");

  // Retry unchanged selection -> reuses identical cid; 409 closes card
  await click(host.querySelector("[data-question-submit]"));
  assert.equal(cids.length, 2);
  assert.equal(cids[0], cids[1], "retry of same payload must keep the same cid");
  assert.equal(host.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "closed");
  assert.equal(host.querySelector("[data-question-closed]")?.textContent, "That question is no longer open.");
});

test("stored question_reply in thread history and closed state render read-only", async (t) => {
  const qMsg = {
    id: "q5",
    n: 5,
    at: 100,
    kind: "wolt",
    wolt: "alpha",
    thread: "t5",
    text: "Fallback",
    question: {
      code: "feedfacecafebeef",
      state: "open",
      questions: [{ question: "Color?", options: [{ label: "Terracotta" }, { label: "Forest" }] }],
    },
  };
  const replyMsg = {
    id: "r5",
    n: 6,
    at: 105,
    kind: "human",
    email: "owner@example.com",
    thread: "t5",
    text: "Forest",
    question_reply: {
      code: "feedfacecafebeef",
      answers: [{ picked: [1], other: "", display: "Forest" }],
    },
  };
  const host = await mountMessage(t, qMsg, { all: [qMsg, replyMsg] });
  assert.equal(host.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "answered");
  assert.match(host.querySelector('[data-option-index="1"]').textContent, /^✓ Forest/);
  assert.equal(host.querySelector('[data-other-toggle="0"]'), null);

  const closedMsg = {
    ...qMsg,
    id: "q6",
    question: { ...qMsg.question, code: "0000111122223333", state: "closed" },
  };
  const closedHost = await mountMessage(t, closedMsg);
  assert.equal(closedHost.querySelector("[data-question-card]")?.getAttribute("data-question-card"), "closed");
  assert.equal(closedHost.querySelector("[data-question-closed]")?.textContent, "Answered or closed in the terminal.");
});

test("sendQuestionReply posts /api/messages, triggers room:refresh on 200, and flags 409 as closed", async () => {
  const origFetch = globalThis.fetch;
  const requests = [];
  let refreshed = 0;
  const onRefresh = () => refreshed++;
  window.addEventListener("room:refresh", onRefresh);
  try {
    globalThis.fetch = async (url, init) => {
      requests.push({ url, body: JSON.parse(init.body) });
      if (requests.length === 1) return new Response(JSON.stringify({ id: "m1" }), { status: 200 });
      if (requests.length === 2)
        return new Response(JSON.stringify({ error: "That question is no longer open." }), { status: 409 });
      return new Response(JSON.stringify({ error: "Bad answer" }), { status: 400 });
    };

    const okRes = await sendQuestionReply("t1", { code: "0123456789abcdef", answers: [{ picked: [0] }] }, "cid-1");
    assert.deepEqual(okRes, { ok: true });
    assert.equal(refreshed, 1);
    assert.deepEqual(requests[0], {
      url: "/api/messages",
      body: {
        thread: "t1",
        cid: "cid-1",
        question_reply: { code: "0123456789abcdef", answers: [{ picked: [0] }] },
      },
    });

    const closedRes = await sendQuestionReply("t1", { code: "0123456789abcdef", answers: [{ picked: [0] }] }, "cid-2");
    assert.deepEqual(closedRes, { ok: false, closed: true, error: "That question is no longer open." });

    const badRes = await sendQuestionReply("t1", { code: "0123456789abcdef", answers: [] }, "cid-3");
    assert.deepEqual(badRes, { ok: false, closed: false, error: "Bad answer" });
  } finally {
    globalThis.fetch = origFetch;
    window.removeEventListener("room:refresh", onRefresh);
  }
});
