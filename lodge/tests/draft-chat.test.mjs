import assert from "node:assert/strict";
import { createServer } from "vite";
globalThis.location ??= new URL("http://native-phone.localhost/");
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
try {
  const { chatsByWolt } = await vite.ssrLoadModule("/src/Home.tsx");
  const state = { me: "me@x", members: { people: [], wolts: [] }, working: {}, seen: {}, tabs: [] };
  const draft = {
    id: "tabc",
    cid: "tabc",
    n: 1.9,
    at: 1,
    kind: "human",
    email: "me@x",
    text: "",
    pending: true,
    draft: "onboardie",
  };
  const [c] = chatsByWolt([draft], new Map(), state, {});
  assert.equal(c.id, "tabc");
  assert.equal(c.wolt, "onboardie", "a new chat with nothing said yet is that wolt's chat");
  const plain = { ...draft, draft: undefined };
  assert.equal(chatsByWolt([plain], new Map(), state, {}).length, 0, "a message with no wolt is still no chat");
  console.log("Draft chats list as the wolt's chat");
} finally {
  await vite.close();
}
