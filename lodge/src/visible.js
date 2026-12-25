// Is anyone looking? The one place that says so for everything that runs by itself (polls, tickers, the relay's
// heartbeat, animations): it stops while the page is hidden, a locked phone or another tab, and goes on when it is back.
// There is one answer, `was`, for whoever stops and whoever starts again. Asking brings it up to date and tells
// everyone, so work that finds the page hidden with no event having said so is started again like any other.
// Plain JS because pipe.js uses it, and that one also runs in node, where there is no page and the answer is always yes.
const listeners = new Set();
let was = true;
// A touch is proof someone is looking, whatever the browser says: a page that is wrongly told it is hidden must not
// stay stopped under the reader's finger. It holds until the browser next says the page's visibility changed.
let touched = false;

function look() {
  if (typeof document === "undefined") return;
  const now = touched || document.visibilityState === "visible";
  if (now === was) return;
  was = now;
  for (const f of [...listeners]) if (listeners.has(f)) f(now);
}

// Asking can call the listeners first, the asker's own among them: ask, then set your timer, clearing the one before.
export const isVisible = () => {
  look();
  return was;
};

// Calls back once each time the page goes out of sight (false) or comes back (true). pageshow and focus are asked
// too: a page the phone froze must not stay stopped because one event never came. A touch says it is in sight.
const EVENTS = ["pageshow", "focus"];
const changed = () => {
  touched = false;
  look();
};
const touch = () => {
  touched = true;
  look();
};
export function onVisibility(f) {
  if (typeof document === "undefined") return () => {};
  look();
  if (!listeners.size) {
    document.addEventListener("visibilitychange", changed);
    window.addEventListener("pointerdown", touch, { capture: true, passive: true });
    for (const e of EVENTS) window.addEventListener(e, look, { capture: true, passive: true });
  }
  const mine = (visible) => f(visible); // the same f twice is two listeners
  listeners.add(mine);
  return () => {
    if (!listeners.delete(mine) || listeners.size) return;
    document.removeEventListener("visibilitychange", changed);
    window.removeEventListener("pointerdown", touch, { capture: true });
    for (const e of EVENTS) window.removeEventListener(e, look, { capture: true });
    touched = false;
  };
}

// setInterval, with no timer at all while the page is hidden. back: what to do at once on return (nothing, if left out).
export function everyVisible(f, ms, back) {
  let timer = 0;
  const run = () => {
    const on = isVisible();
    clearInterval(timer);
    if (on) timer = setInterval(() => isVisible() && f(), ms);
  };
  const off = onVisibility((on) => {
    if (on) back?.();
    run();
  });
  run();
  return () => {
    clearInterval(timer);
    off();
  };
}
