// The scrollbar part of templates/tui.html, on a stand-in page.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const html = fs.readFileSync(new URL("../templates/tui.html", import.meta.url), "utf8");
const part = html.slice(html.indexOf("  // ── Scrollbar ──"), html.indexOf("  // ── Copy ──"));
const el = () => ({ on: {}, style: {}, hidden: true, firstElementChild: { style: {} }, clientHeight: 600, scrollTop: 0,
  classList: { add() {}, remove() {} }, addEventListener(n, f) { this.on[n] = f; } });

test("the native bar follows tmux and moves it", () => {
  const bar = el(), thumb = el(), native = el(), sent = [], timers = {};
  const document = { hidden: false, getElementById: (id) => ({ scrollbar: bar, "scrollbar-thumb": thumb, nativebar: native })[id] };
  const ws = { readyState: 1, send: (d) => sent.push(JSON.parse(d)) };
  const show = new Function("document", "ws", "WebSocket", "setInterval", "term", `${part}\nreturn showScroll;`)(
    document, ws, { OPEN: 1 }, (f, ms) => { timers[ms] = f; }, { focus() {} });
  const tmux = (state) => show(new TextEncoder().encode(JSON.stringify(state)));

  tmux({ history: 300, up: 0, rows: 30 });
  assert.equal(native.firstElementChild.style.height, "6600px");
  assert.equal(native.scrollTop, 6000, "live is the bottom");
  native.on.scroll(); timers[60]();
  assert.deepEqual(sent, [], "the page's own move asks tmux nothing");

  native.scrollTop = 4000; native.on.scroll(); timers[60]();
  assert.deepEqual(sent.pop(), { type: "scroll", up: 100 });
  tmux({ history: 300, up: 0, rows: 30 });
  assert.equal(native.scrollTop, 4000, "an answer from before the move does not pull it back");
});
