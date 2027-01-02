// A link ending in #addroom=NAME&url=LINK saves a room on this phone: from the Lodge's own window, never from a frame.
import assert from "node:assert/strict";
import test from "node:test";
import { JSDOM } from "jsdom";
import { createServer } from "vite";

const LINK = `#addroom=pals&url=${encodeURIComponent("https://room.example/r/x")}`;
const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  appType: "custom",
  logLevel: "error",
});
test.after(() => vite.close());

async function opened(path, framed) {
  const dom = new JSDOM("<!doctype html><body></body>", { url: `https://lodge.example${path}${LINK}` });
  if (framed) Object.defineProperty(dom.window, "parent", { value: {}, configurable: true });
  for (const key of ["window", "document", "navigator", "location", "history", "localStorage", "HTMLElement"])
    Object.defineProperty(globalThis, key, { value: dom.window[key], configurable: true });
  window.matchMedia = (media) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} });
  globalThis.addEventListener = window.addEventListener.bind(window);
  globalThis.removeEventListener = window.removeEventListener.bind(window);
  vite.moduleGraph.invalidateAll();
  await vite.ssrLoadModule("/src/Menu.tsx");
  return JSON.parse(localStorage.getItem("lodge.rooms") || "[]");
}

test("the owner's own link adds the room and cleans the address", async () => {
  assert.deepEqual(await opened("/", false), [{ name: "pals", url: "https://room.example/r/x" }]);
  assert.equal(location.hash, "");
});

test("an app that frames the chat adds no room, however it writes the address", async () => {
  for (const path of ["/lodge-embed?app=lessons", "/%6Codge-embed?app=lessons"])
    assert.deepEqual(await opened(path, true), []);
});
