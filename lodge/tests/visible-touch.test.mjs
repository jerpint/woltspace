// A page the browser wrongly calls hidden does not stay stopped once it is touched.
import assert from "node:assert/strict";
import test from "node:test";
import { page } from "./visibility.mjs";

const { w, hide, show, slip } = page();
const { isVisible, onVisibility, everyVisible } = await import("../src/visible.js");
const touch = () => w.dispatchEvent(new w.Event("pointerdown"));

test("a touch on a page called hidden starts things again", (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  let ticks = 0;
  const said = [];
  const off = onVisibility((on) => said.push(on));
  const stop = everyVisible(() => ticks++, 1000);
  hide();
  t.mock.timers.tick(5000);
  assert.equal(ticks, 0);
  assert.equal(isVisible(), false);
  touch();
  assert.equal(isVisible(), true);
  t.mock.timers.tick(3000);
  assert.equal(ticks, 3);
  assert.deepEqual(said, [false, true]);
  stop();
  off();
  show(true);
});

test("the browser saying hidden again after a touch stops them again", (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  let ticks = 0;
  const stop = everyVisible(() => ticks++, 1000);
  slip(false);
  touch();
  t.mock.timers.tick(2000);
  assert.equal(ticks, 2);
  hide();
  t.mock.timers.tick(5000);
  assert.equal(ticks, 2);
  assert.equal(isVisible(), false);
  show(true);
  t.mock.timers.tick(1000);
  assert.equal(ticks, 3);
  stop();
});

test("a touch on a page in sight changes nothing: hidden with no event is still found", (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  let ticks = 0;
  const stop = everyVisible(() => ticks++, 1000);
  touch();
  slip(false);
  t.mock.timers.tick(5000);
  assert.equal(ticks, 0);
  assert.equal(isVisible(), false);
  stop();
  show(true);
});

test("a touch stops counting after five minutes without another, and when the page leaves", (t) => {
  t.mock.timers.enable({ apis: ["setInterval", "Date"] });
  const stop = everyVisible(() => {}, 1000);
  slip(false);
  touch();
  t.mock.timers.tick(4 * 60_000);
  assert.equal(isVisible(), true);
  touch();
  t.mock.timers.tick(4 * 60_000);
  assert.equal(isVisible(), true);
  t.mock.timers.tick(61_000);
  assert.equal(isVisible(), false);
  touch();
  assert.equal(isVisible(), true);
  w.dispatchEvent(new w.Event("pagehide"));
  assert.equal(isVisible(), false);
  stop();
  show(true);
});
