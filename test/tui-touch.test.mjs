// The touch-scroll part of templates/tui.html, on a stand-in page.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const html = fs.readFileSync(new URL("../templates/tui.html", import.meta.url), "utf8");
const part = html.slice(html.indexOf("  // Touch scroll"), html.indexOf("  // Auto-resume dead sessions"));
const el = () => ({ on: {}, addEventListener(n, f) { this.on[n] = f; }, querySelector: () => null,
  getBoundingClientRect: () => ({ left: 10, top: 50, width: 800, height: 600 }) });
const termEl = el(), line = el(), sent = [];
let frames = [], clock = 0;  // the page's animation frames, run by hand
new Function("document", "window", "term", "ws", "WebSocket", "requestAnimationFrame", "cancelAnimationFrame", "performance", part)(
  { getElementById: () => termEl }, { ontouchstart: null }, { cols: 80, rows: 30 }, { readyState: 1, send: (d) => sent.push(d) }, { OPEN: 1 },
  (f) => frames.push(f), () => { frames = []; }, { now: () => clock });
// The touched line leaves the page at the first scroll: from then on only the line itself hears the finger.
const touch = (name, x, y, at) => (name === "touchstart" ? termEl : line).on[name]({ target: line, timeStamp: at, touches: [{ clientX: x, clientY: y }] });
const lift = (at) => line.on.touchend({ target: line, timeStamp: at, touches: [] });
const steps = () => sent.join("").split("M").length - 1;
const glide = () => { let ms = 0; while (frames.length && ms < 60000) { clock += 16; ms += 16; frames.shift()(clock); } return ms; };
test("touch scroll", () => {
  touch("touchstart", 415, 355, 0);
  for (let y = 354, at = 16; y >= 325; y--, at += 16) touch("touchmove", 415, y, at);  // a slow swipe, 1 px at a time
  assert.deepEqual(sent, ["\x1b[<65;41;15M"], "one step after 25 px, under the finger");
  lift(500); assert.equal(frames.length, 0, "a slow swipe stops with the finger");
  sent.length = 0; touch("touchstart", 0, 300, 1000); touch("touchmove", 0, 360, 1016);
  assert.deepEqual(sent, ["\x1b[<64;1;16M".repeat(2)], "a fast one: two steps the other way, inside the terminal");
  lift(1500); assert.equal(frames.length, 0, "held still before lifting: no glide");
});
test("a flick glides on, and a touch stops it", () => {
  const flick = (start) => { touch("touchstart", 415, 500, start); for (let i = 1; i <= 5; i++) touch("touchmove", 415, 500 - 20 * i, start + 16 * i); lift(start + 85); };
  sent.length = 0; flick(2000);
  const during = steps(), ms = glide();
  assert.equal(during, 4, "100 px under the finger");
  assert(steps() - during >= 10, "it keeps scrolling after the lift");
  assert(ms > 500 && ms < 5000, "and comes to rest by itself");
  assert(sent.every((s) => /^(\x1b\[<65;41;\d+M)+$/.test(s)), "the same way, in the same pane");
  sent.length = 0; flick(9000); frames.shift()(clock += 16);
  const before = steps(); touch("touchstart", 415, 300, 9200);
  assert.equal(frames.length, 0, "a finger down ends the glide"); assert.equal(glide(), 0); assert.equal(steps(), before);
});
