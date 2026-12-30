// A late patch into an already-shown message (src/room.ts): a page card's new version, a voice
// note's words once heard, or (today unused) an audio url — whichever the patch carries.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

// room.ts pulls in relay.ts, which reads the bare `location` global at module load (whether this
// page is a relay room): a stand-in, not a real page, is enough for applyPatch alone.
globalThis.location ??= { pathname: "/", hash: "" };

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { applyPatch } = await vite.ssrLoadModule("/src/patch.ts");
await vite.close();

const VOICE = { n: 1, id: "v1", at: 0, kind: "human", audio: "voice1.ogg", seconds: 4 };

test("a late transcript fills in a voice bubble's words, keeping its audio", () => {
  const patched = applyPatch(VOICE, { n: 2, id: "p1", at: 1, kind: "patch", of: "v1", text: "hello there" });
  assert.deepEqual(patched, { ...VOICE, text: "hello there" });
});

test("a page patch still wins over text or audio, unchanged from before this hook", () => {
  const card = { n: 1, id: "pg1", at: 0, kind: "wolt", page: { id: "pg1", title: "old", v: 1 } };
  const patched = applyPatch(card, {
    n: 2,
    id: "pp1",
    at: 1,
    kind: "patch",
    of: "pg1",
    page: { id: "pg1", title: "new", v: 2 },
  });
  assert.deepEqual(patched.page, { id: "pg1", title: "new", v: 2 });
});

test("an audio-only patch (no text) still works, unchanged from before this hook", () => {
  const patched = applyPatch(
    { ...VOICE, audio: "local" },
    { n: 2, id: "p1", at: 1, kind: "patch", of: "v1", audio: "voice1.ogg" },
  );
  assert.equal(patched.audio, "voice1.ogg");
});

test("a question patch updates a question card's state while keeping message text and metadata", () => {
  const qMsg = {
    n: 3,
    id: "q1",
    at: 2,
    kind: "wolt",
    text: "Question fallback",
    meta: { via: "notify (terminal)", push: "question" },
    question: {
      code: "0123456789abcdef",
      state: "open",
      questions: [{ question: "Pick one?", options: [{ label: "A" }, { label: "B" }] }],
    },
  };
  const nextQuestion = { ...qMsg.question, state: "closed" };
  const patched = applyPatch(qMsg, {
    n: 4,
    id: "pq1",
    at: 3,
    kind: "patch",
    of: "q1",
    question: nextQuestion,
  });
  assert.deepEqual(patched, { ...qMsg, question: nextQuestion });
});
