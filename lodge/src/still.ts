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

// ref={stillOffscreen}: what is inside, while it is scrolled out of view
export function stillOffscreen(el: HTMLElement | null) {
  if (!el || typeof IntersectionObserver === "undefined") return;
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
