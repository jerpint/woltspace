// The working line's box: as wide as what it says, gliding to the next width when the words change.
import { useLayoutEffect, useRef, type ReactNode } from "react";

export function FitRow({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => {
      const was = el.getBoundingClientRect().width;
      el.style.transition = "none";
      el.style.width = "max-content";
      const next = Math.ceil(el.getBoundingClientRect().width);
      el.style.width = `${was}px`;
      el.getBoundingClientRect(); // the browser takes note of it, so there is something to glide from
      el.style.transition = "";
      el.style.width = `${next}px`;
    };
    el.style.width = `${Math.ceil(el.getBoundingClientRect().width)}px`;
    const words = new MutationObserver(fit);
    words.observe(el, { childList: true, characterData: true, subtree: true });
    return () => words.disconnect();
  }, []);
  // never wider than max-w-105, and narrower where there is no room: the words end in an ellipsis
  return (
    <div ref={box} className="flex min-w-0 max-w-105 transition-[width] duration-300 motion-reduce:transition-none">
      {children}
    </div>
  );
}
