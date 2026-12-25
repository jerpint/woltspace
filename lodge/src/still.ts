// Freezes the drawn motion (CSS animations) where nobody can see it. The rule is in index.css, "nobody can see it";
// this only marks what is out of sight. Nothing is drawn again for it: the marks are attributes, not React state.
import { isVisible, onVisibility } from "./visible.js";

// the whole page, while it is hidden
export function stillWhileHidden() {
  const mark = (visible: boolean) => {
    document.documentElement.toggleAttribute("data-hidden", !visible);
  };
  mark(isVisible());
  return onVisibility(mark);
}

// ref={stillOffscreen}: what is inside, while it is scrolled out of view. It is also what rests (below): the scenery.
export function stillOffscreen(el: HTMLElement | null) {
  if (!el || typeof IntersectionObserver === "undefined") return;
  el.setAttribute("data-scenery", "");
  const io = new IntersectionObserver(
    (seen) => {
      // by how much shows, not isIntersecting: that is also true for the sky tucked exactly against the list's top edge
      el.toggleAttribute("data-offscreen", !((seen.at(-1)?.intersectionRatio ?? 1) > 0));
    },
    { threshold: [0, 0.001] },
  );
  io.observe(el);
  return () => io.disconnect();
}

// The scenery plays for a while after the reader opens the page or touches it, then holds still until the next touch:
// drawn motion that loops forever costs the same in the tenth minute as in the first, and nobody watches it that long.
// Only the loops hold (the rule in index.css, "the scenery rests"); something that arrives meanwhile still arrives.
export const REST = 5000;
export function restWhenQuiet(ms = REST) {
  const root = document.documentElement;
  let timer: ReturnType<typeof setTimeout> | undefined,
    at = Date.now();
  const arm = (wait: number) => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const left = at + ms - Date.now();
      if (left > 0) arm(left);
      else root.setAttribute("data-rest", "");
    }, wait);
  };
  const stir = () => {
    at = Date.now();
    if (!root.hasAttribute("data-rest")) return;
    root.removeAttribute("data-rest");
    arm(ms);
  };
  const EVENTS = ["pointerdown", "keydown", "wheel"];
  for (const e of EVENTS) window.addEventListener(e, stir, { capture: true, passive: true });
  // coming back into sight counts as opening it; out of sight nothing is armed, the page is held anyway
  const off = onVisibility((visible) => {
    clearTimeout(timer);
    root.removeAttribute("data-rest");
    at = Date.now();
    if (visible) arm(ms);
  });
  if (isVisible()) arm(ms);
  return () => {
    clearTimeout(timer);
    off();
    for (const e of EVENTS) window.removeEventListener(e, stir, { capture: true });
    root.removeAttribute("data-rest");
  };
}
