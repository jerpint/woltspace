// The touch-scroll part of templates/tui.html, on a stand-in page.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const html = fs.readFileSync(new URL("../templates/tui.html", import.meta.url), "utf8");
const part = html.slice(html.indexOf("  // Touch scroll"), html.indexOf("  // Auto-resume dead sessions"));
const el = () => ({ on: {}, addEventListener(n, f) { this.on[n] = f; }, querySelector: () => null,
  getBoundingClientRect: () => ({ left: 10, top: 50, width: 800, height: 600 }) });
const termEl = el(), line = el(), sent = [];
new Function("document", "window", "term", "ws", "WebSocket", part)(
  { getElementById: () => termEl }, { ontouchstart: null }, { cols: 80, rows: 30 }, { readyState: 1, send: (d) => sent.push(d) }, { OPEN: 1 });
// The touched line leaves the page at the first scroll: from then on only the line itself hears the finger.
const touch = (name, x, y) => (name === "touchstart" ? termEl : line).on[name]({ target: line, touches: [{ clientX: x, clientY: y }] });
test("touch scroll", () => {
  touch("touchstart", 415, 355);
  for (let y = 354; y >= 325; y--) touch("touchmove", 415, y);  // a slow swipe, 1 px at a time
  assert.deepEqual(sent, ["\x1b[<65;41;15M"], "one step after 25 px, under the finger");
  sent.length = 0; touch("touchstart", 0, 300); touch("touchmove", 0, 360);
  assert.deepEqual(sent, ["\x1b[<64;1;16M".repeat(2)], "a fast one: two steps the other way, inside the terminal");
});
