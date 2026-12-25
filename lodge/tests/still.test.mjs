// The drawn motion holds still where nobody can see it (src/still.ts and its rule in index.css). jsdom runs no animation,
// so this works out from the page's own style sheets which elements would be moving, as a browser's cascade would.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { createServer } from "vite";
import { page } from "./visibility.mjs";

const { hide, show, slip } = page();
const watched = new Map();
globalThis.IntersectionObserver = class {
  constructor(f, options) {
    this.f = f;
    this.options = options;
  }
  observe(el) {
    watched.set(el, this);
    this.el = el;
  }
  disconnect() {
    watched.delete(this.el);
  }
};
const scroll = (el, ratio) => watched.get(el).f([{ isIntersecting: true, intersectionRatio: ratio }]);
const { default: React, act } = await import("react");
const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { WoltStrip } = await vite.ssrLoadModule("/src/WoltStrip.tsx");
const { LodgeScene } = await vite.ssrLoadModule("/src/LodgeScene.tsx");
const { stillWhileHidden, restWhenQuiet, REST } = await vite.ssrLoadModule("/src/still.ts");
const { isVisible } = await vite.ssrLoadModule("/src/visible.js");
await vite.close();

const src = new URL("../src/", import.meta.url);
const css = readdirSync(src)
  .filter((f) => f.endsWith(".css"))
  .map((f) => readFileSync(new URL(f, src), "utf8"))
  .join("\n")
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/@media \(prefers-reduced-motion[^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}/g, "")
  .replace(/@keyframes [^{]*\{(?:[^{}]*\{[^{}]*\})*\s*\}/g, "");
// [selector, its body] for each rule that starts an animation, and for each that holds one
const rules = [...css.matchAll(/([^{};]+)\{([^{}]*)\}/g)].flatMap(([, sel, body]) =>
  sel
    .split(/,(?![^(]*\))/)
    .map((s) => [s.trim(), body])
    .filter(([, b]) => /animation(-play-state)?:/.test(b)),
);
const starts = rules.filter(([, b]) => /animation:/.test(b)),
  forever = starts.filter(([, b]) => /infinite/.test(b)),
  holds = rules.filter(([s, b]) => s.startsWith(":root") && /animation-play-state:\s*paused/.test(b));
// how strong a selector is: ids, then classes, attributes and pseudo-classes (:not and :has count as what is in them)
const weight = (s) => [
  (s.match(/#[\w-]+/g) || []).length,
  (s.replace(/:(not|has|is)\(/g, "(").match(/\.[\w-]+|\[[^\]]*\]|(?<!:):[\w-]+/g) || []).length,
];

const held = (el) =>
  holds.some(([s]) => {
    // the list behind a chat that is being swiped aside: jsdom has no :has(~ …), so that part is looked at by hand
    const plain = s.replace(":not(:has(~ [data-swiping]))", "");
    if (plain === s) return el.matches(s);
    const list = el.parentElement?.closest("[data-covered]");
    return el.matches(plain) && !list?.parentElement.querySelector(":scope > [data-swiping]");
  });
const drawn = () => [...document.body.querySelectorAll("*")].filter((el) => forever.some(([s]) => el.matches(s)));
const moving = () => drawn().filter((el) => !held(el)).length;

async function mount(t, element) {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () => root.render(element));
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
    assert.equal(watched.size, 0, "no watcher left behind");
  });
  return host;
}
const wolts = ["rocky", "pip", "moss"].map((wolt) => ({ wolt, owner: "a@b", creature: "raccoon" }));
const state = {
  title: "x",
  me: "a@b",
  members: { people: [], wolts },
  working: { rocky: true },
  unreachable: { moss: 1 },
  seen: {},
  tabs: [],
};
const strip = () =>
  React.createElement(WoltStrip, {
    state,
    person: () => ({ name: "a", color: "#111" }),
    open: true,
    only: ["rocky", "pip", "moss"],
  });

test("the rules that hold motion win from every rule that starts it", () => {
  assert.equal(holds.length, 9);
  assert.ok(forever.length > 25, `${forever.length} rules that never end`);
  for (const [h] of holds)
    for (const [s] of starts) {
      const [a, b] = [weight(h), weight(s)];
      assert.ok(b[0] === 0 && a[1] > b[1], `${h} against ${s}`);
    }
  assert.ok(!/animation[^;]*!important/.test(css), "nothing starts one with !important");
});

test("hidden, nothing on the home screen moves; back in sight, all of it does", async (t) => {
  localStorage.setItem("sky", "night"); // 40 stars
  const off = stillWhileHidden();
  t.after(off);
  await mount(t, React.createElement("div", null, strip(), React.createElement(LodgeScene)));
  const all = moving();
  t.diagnostic(`elements with an endless animation: ${all} in sight`);
  assert.ok(all > 60);
  hide();
  t.diagnostic(`${moving()} moving while hidden`);
  assert.equal(moving(), 0);
  show(true);
  assert.equal(moving(), all);
});

test("whoever finds the page hidden or back, the motion follows, with no event at all", (t) => {
  t.after(stillWhileHidden());
  const marked = () => document.documentElement.hasAttribute("data-hidden");
  slip(false);
  isVisible(); // a poll or a ticker looks
  assert.equal(marked(), true);
  slip(true);
  isVisible();
  assert.equal(marked(), false);
});

test("the sky tucked above the list holds still until it is pulled into view", async (t) => {
  localStorage.setItem("sky", "night");
  const host = await mount(t, strip());
  const [sky, meadow] = [...watched.keys()];
  assert.ok(sky.querySelector(".twinkle") && meadow.querySelector(".gnaw-img"));
  assert.deepEqual(watched.get(sky).options.threshold, [0, 0.001]);
  const all = moving();
  scroll(sky, 0); // exactly against the edge: "intersecting", with nothing of it showing
  assert.equal(sky.querySelectorAll(".twinkle").length, 40);
  t.diagnostic(`strip: ${all} moving, ${moving()} with the sky tucked away`);
  assert.ok(all - moving() >= 40);
  scroll(meadow, 0);
  assert.equal(moving(), 0);
  scroll(meadow, 0.3);
  scroll(sky, 0.01);
  assert.equal(moving(), all);
  assert.ok(host.isConnected);
});

test("the list behind an open chat holds still, and moves while the chat is swiped aside", async (t) => {
  const behind = (covered, chat, swiping) =>
    React.createElement(
      "div",
      null,
      React.createElement("div", { "data-covered": covered || undefined }, strip()),
      chat && React.createElement("div", { "data-swiping": swiping ? "" : undefined }),
    );
  const host = await mount(t, behind(false, false));
  const all = moving();
  assert.ok(all > 0);
  host.firstChild.firstChild.setAttribute("data-covered", "true");
  assert.equal(moving(), 0);
  const chat = document.createElement("div");
  host.firstChild.append(chat);
  assert.equal(moving(), 0);
  chat.toggleAttribute("data-swiping", true);
  assert.equal(moving(), all);
  chat.remove();
});

test("the scenery rests a few seconds after the last touch, and a touch wakes it", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"] });
  const root = document.documentElement,
    resting = () => root.hasAttribute("data-rest"),
    touch = () => window.dispatchEvent(new window.Event("pointerdown"));
  const off = restWhenQuiet();
  t.mock.timers.tick(REST - 1);
  assert.ok(!resting(), "it plays first");
  t.mock.timers.tick(1);
  assert.ok(resting());
  touch();
  assert.ok(!resting(), "a touch wakes it");
  t.mock.timers.tick(REST - 1000);
  touch(); // a touch while it plays puts the rest off
  t.mock.timers.tick(REST - 1);
  assert.ok(!resting());
  t.mock.timers.tick(1);
  assert.ok(resting());
  hide(); // out of sight the whole page is held: no rest is kept, none is waited for
  assert.ok(!resting());
  t.mock.timers.tick(REST * 3);
  assert.ok(!resting());
  show(true); // back in sight is like opening it
  t.mock.timers.tick(REST - 1);
  assert.ok(!resting());
  t.mock.timers.tick(1);
  assert.ok(resting());
  off();
  assert.ok(!resting(), "nothing left behind");
  t.mock.timers.tick(REST * 3);
  touch();
  assert.ok(!resting());
});

test("at rest the home screen's loops hold, and only the loops", async (t) => {
  const host = await mount(t, strip());
  const root = document.documentElement;
  const all = moving();
  assert.ok(all > 3, `${all} moving`);
  assert.ok(host.querySelector("[data-scenery] .gnaw-row .lore.new"), "the working wolt's label is scenery");
  root.setAttribute("data-rest", "");
  assert.equal(moving(), 0);
  root.removeAttribute("data-rest");
  assert.equal(moving(), all);
  // what arrives and what loops share an element twice: the play states must be in the order of the animations
  const body = (sel) => rules.filter(([s2]) => s2 === sel).map(([, b]) => b.replace(/\s+/g, " "));
  const order = (sel) =>
    body(sel)
      .find((b) => /animation:/.test(b))
      .match(/animation:([^;]*)/)[1];
  const state2 = (sel) => body(`:root:root:root[data-rest] [data-scenery] ${sel}`)[0].match(/play-state:([^;]*)/)[1];
  for (const sel of [".lore.new", ".gnaw-row"]) {
    const loops = order(sel)
      .split(",")
      .map((a) => (/infinite/.test(a) ? "paused" : "running"));
    assert.deepEqual(
      state2(sel)
        .split(",")
        .map((x) => x.trim()),
      loops,
      sel,
    );
  }
  // a one-off in the scene plays out
  for (const sel of [".ls-peek", ".ls-fish", ".ls-float"]) {
    assert.ok(!/infinite/.test(order(sel)), sel);
    assert.equal(state2(sel).trim(), "running", sel);
  }
});
