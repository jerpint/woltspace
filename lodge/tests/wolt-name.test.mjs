// room.ts's woltName: wherever the page draws a wolt's own name (the chats list, the strip, a message's sender, the
// command menu, …), it reads the room's rename if there is one, never the bare folder name.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

globalThis.location = { pathname: "/", hash: "" }; // relay.ts reads it at import time, to find a room in the address

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { woltName } = await vite.ssrLoadModule("/src/room.ts");
await vite.close();

const WOLTS = [
  { wolt: "rocky", owner: "owner@example.com", creature: "raccoon", display_name: "Rocky Raccoon" },
  { wolt: "birch", owner: "owner@example.com", creature: "beaver" },
];

test("a wolt with a rename shows it", () => {
  assert.equal(woltName("rocky", WOLTS), "Rocky Raccoon");
});

test("a wolt with no rename falls back to its folder name", () => {
  assert.equal(woltName("birch", WOLTS), "birch");
});

test("a wolt the room doesn't list falls back to the id it was asked for", () => {
  assert.equal(woltName("nobody", WOLTS), "nobody");
});

test("no id at all comes back empty, not 'undefined'", () => {
  assert.equal(woltName(undefined, WOLTS), "");
});
