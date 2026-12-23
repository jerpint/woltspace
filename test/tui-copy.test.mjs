// The copy and paste part of templates/tui.html, on a stand-in page.
import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";

const html = fs.readFileSync(new URL("../templates/tui.html", import.meta.url), "utf8");
const part = html.slice(html.indexOf("  // ── Copy ──"), html.indexOf("  term.onData("));
const el = () => ({ on: {}, hidden: true, addEventListener(n, f) { this.on[n] = f; }, querySelector: () => null,
  getBoundingClientRect: () => ({ left: 10, top: 50, width: 800, height: 600 }) });
const noteEl = el(), lineEl = Object.assign(el(), { style: { setProperty() {} } }), termEl = el(), copied = [], win = el();
let late, osc, refuse = false, strict = false, during = false, hand = true;
let rendered, keys, words = "";
const term = { cols: 80, rows: 30, options: { fontSize: 13 }, onRender: (f) => { rendered = f; }, attachCustomKeyEventHandler: (f) => { keys = f; },
  buffer: { active: { viewportY: 0, getLine: (y) => ({ translateToString: () => (y === 27 ? words : "") }) } }, parser: { registerOscHandler: (n, f) => { assert.equal(n, 52); osc = f; } } };
const navigator = { platform: "Win32", clipboard: {
  writeText: async (t) => { if (refuse || strict) throw new Error("no gesture"); copied.push(t); },
  write: async ([item]) => { if (refuse || (strict && !during)) throw new Error("no gesture"); copied.push(await (await item["text/plain"]).text()); } } };
class ClipboardItem { constructor(x) { Object.assign(this, x); } }
const page = { getElementById: (id) => (id === "terminal" ? termEl : id === "copy-line" ? lineEl : noteEl), querySelector: () => termEl, activeElement: null, body: { append() {} },
  createElement: () => ({ style: {}, select() {}, remove() {} }), execCommand: () => { if (hand) copied.push("by hand"); return hand; } };
const mouse = (x0, x1, detail = 1) => { termEl.on.mousedown({ button: 0, clientX: x0, clientY: 60 }); during = true; win.on.mouseup({ detail, clientX: x1, clientY: 60 }); during = false; };
new Function("document", "window", "term", "navigator", "setTimeout", "ClipboardItem", part)(
  page, Object.assign(win, { ClipboardItem }), term,
  navigator, (f, ms) => { if (ms === 2000) late = f; }, ClipboardItem);
const tick = () => new Promise((r) => setImmediate(r)), b64 = (t) => Buffer.from(t).toString("base64");
test("terminal copy and paste", async () => {
  assert.equal(osc("c;" + b64("héllo 🦫\nline")), true); await tick();
  assert.deepEqual(copied, ["héllo 🦫\nline"]); assert.match(noteEl.textContent, /^copied \d+ chars$/);
  assert.equal(osc(";" + b64("x")), true); await tick(); assert.equal(copied.pop(), "x", "tmux names no clipboard");
  for (const odd of ["c;?", "c;", "c;%%%"]) assert.equal(osc(odd), true);
  await tick(); assert.equal(copied.length, 1, "no reading, no rubbish");
  strict = true; mouse(10, 200); await tick(); assert.equal(copied.length, 1, "nothing before the text is there");
  osc("c;" + b64("selected")); await tick(); await tick();
  assert.equal(copied.pop(), "selected", "a browser that allows it only during the click"); assert.match(noteEl.textContent, /^copied \d+ chars$/);
  mouse(10, 10, 2); osc("c;" + b64("word")); await tick(); await tick(); assert.equal(copied.pop(), "word", "a double click selects too");
  late = null; mouse(10, 11); assert.equal(late, null, "a plain click claims nothing");
  mouse(10, 200); late(); await tick(); assert.equal(copied.length, 1, "a drag that copied nothing leaves the clipboard alone");
  refuse = true; osc("c;" + b64("later")); await tick(); await tick(); assert.equal(copied.pop(), "by hand");
  words = "x".repeat(40) + "copied 5 chars to tmux buffer · paste with prefix + ]"; rendered();
  assert.equal(lineEl.textContent, "copied 5 chars", "Claude Code's line, without tmux"); assert(!lineEl.hidden); assert(noteEl.hidden, "said once");
  assert.equal(lineEl.style.left, "410px"); words = ""; rendered(); assert(lineEl.hidden);
  const key = (more) => keys({ key: "v", ctrlKey: true, altKey: false, metaKey: false, ...more });
  assert.equal(key({}), false, "Ctrl+V is the browser's"); assert.equal(key({ ctrlKey: false }), true); assert.equal(key({ key: "c" }), true);
  hand = false; osc("c;" + b64("later")); await tick(); await tick(); assert.equal(noteEl.textContent, "this browser did not allow copying");
});
