// The small chat knows itself however its address is spelled, so a frame never gets the whole Lodge instead.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { isEmbedPath } from "../src/embedPath.ts";

test("the chat's address is the chat in every spelling the server takes for it", () => {
  for (const path of ["/lodge-embed", "/lodge-embed/", "/%6Codge-embed", "/lodge%2Dembed", "/lodge-embe%64/"])
    assert.equal(isEmbedPath(path), true, path);
  for (const path of ["/", "/lodge-embedded", "/x/lodge-embed", "/%256Codge-embed", "/%E0%A4%A", "/lodge-embed%"])
    assert.equal(isEmbedPath(path), false, path);
});

test("the page picks what to draw by that alone", () => {
  const main = readFileSync(new URL("../src/main.tsx", import.meta.url), "utf8");
  assert.match(main, /const embed = isEmbedPath\(location\.pathname\);/);
  assert.equal(main.match(/location\.pathname/g).length, 1);
});
