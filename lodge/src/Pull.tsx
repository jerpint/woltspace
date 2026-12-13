// A lodge phone's home scrolls over a sky that is a peek, not a place: let go and home springs back over it.
// The sky's top is the end of the world (no bounce past it). Pull far enough (most of the sky showing) and the lodge's
// beaver whirls in the sky while the page asks the room for news, then home springs back.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { animate } from "motion";
import { UPPER } from "./Sky";

const FAR = UPPER * 0.45; // let go with the list this close to the very top: refresh
const WHIRL = 1100; // the beaver's turn in the sky lasts at least this long
const REFRESH_LIMIT = 8000; // a stalled request must not leave the pull interaction holding forever

export function PullHome({ onRefresh, children }: { onRefresh?: () => Promise<unknown>; children: ReactNode }) {
  const el = useRef<HTMLDivElement | null>(null),
    touching = useRef(false),
    springing = useRef<{ stop: () => void } | null>(null),
    deepest = useRef(UPPER),
    holding = useRef(false);
  const springTimeout = useRef(0);
  const refreshTimeout = useRef(0),
    settleTimeout = useRef(0),
    mounted = useRef(true);
  const [busy, setBusy] = useState(false);
  const stopSpring = () => {
    clearTimeout(springTimeout.current);
    springTimeout.current = 0;
    springing.current?.stop();
    springing.current = null;
  };
  const spring = () => {
    const l = el.current;
    if (!l || touching.current || holding.current || springing.current || l.scrollTop >= UPPER) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      l.scrollTop = UPPER;
      return;
    }
    springing.current = animate(l.scrollTop, UPPER, {
      type: "spring",
      stiffness: 260,
      damping: 32,
      onUpdate: (position) => {
        l.scrollTop = position;
      },
      onComplete: () => {
        clearTimeout(springTimeout.current);
        springTimeout.current = 0;
        springing.current = null;
      },
    });
    // A suspended animation must never leave the list locked against later pulls.
    springTimeout.current = window.setTimeout(() => {
      stopSpring();
      if (!touching.current && !holding.current) l.scrollTop = UPPER;
    }, 1400);
  };
  const refresh = () => {
    if (holding.current || !onRefresh) return spring();
    holding.current = true;
    setBusy(true);
    const t0 = Date.now();
    let finished = false;
    const finish = () => {
      if (finished || !mounted.current) return;
      finished = true;
      clearTimeout(refreshTimeout.current);
      clearTimeout(settleTimeout.current);
      holding.current = false;
      setBusy(false);
      spring();
    };
    refreshTimeout.current = window.setTimeout(finish, REFRESH_LIMIT);
    Promise.resolve()
      .then(onRefresh)
      .catch(() => {})
      .finally(() => {
        if (!finished && mounted.current)
          settleTimeout.current = window.setTimeout(finish, Math.max(0, WHIRL - (Date.now() - t0)));
      });
  };
  // no rubber band past the top of the sky: Safari bounces anyway unless the drag itself is stopped there
  useEffect(() => {
    const l = el.current;
    if (!l) return;
    let y = 0;
    const start = (e: TouchEvent) => {
      y = e.touches[0]?.clientY ?? 0;
    };
    const move = (e: TouchEvent) => {
      const now = e.touches[0]?.clientY ?? 0;
      if (l.scrollTop <= 0 && now > y && e.cancelable) e.preventDefault();
      y = now;
    };
    l.addEventListener("touchstart", start, { passive: true });
    l.addEventListener("touchmove", move, { passive: false });
    return () => {
      l.removeEventListener("touchstart", start);
      l.removeEventListener("touchmove", move);
    };
  }, []);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      holding.current = false;
      clearTimeout(refreshTimeout.current);
      clearTimeout(settleTimeout.current);
      stopSpring();
    };
  }, []);
  return (
    <div className="flex-1 min-h-0 relative flex flex-col">
      {busy && (
        <img
          src="/room-icon.png"
          alt=""
          aria-label="Refreshing"
          className="pointer-events-none absolute left-1/2 top-16 z-10 -ml-7 w-14 h-14 rounded-full ring-2 ring-white/80 shadow-[0_4px_14px_#18100a40] animate-[whirl_1.1s_cubic-bezier(.3,.7,.3,1)_both]"
        />
      )}
      <div
        ref={(l) => {
          el.current = l;
          if (l && !l.dataset.tucked) {
            l.scrollTop = UPPER;
            l.dataset.tucked = "1";
          }
        }}
        onTouchStart={() => {
          if (holding.current) return;
          touching.current = true;
          deepest.current = UPPER;
          stopSpring();
        }}
        onTouchEnd={() => {
          if (!touching.current) return;
          touching.current = false;
          if (deepest.current <= FAR) refresh();
          else spring();
        }}
        onTouchCancel={() => {
          if (!touching.current) return;
          touching.current = false;
          spring();
        }}
        onScroll={() => {
          const l = el.current;
          if (!l) return;
          if (touching.current) deepest.current = Math.min(deepest.current, l.scrollTop);
          else spring();
        }}
        className="flex-1 min-h-0 overflow-y-auto [overscroll-behavior-y:none]"
      >
        <div style={{ minHeight: `calc(100% + ${UPPER}px)` }}>{children}</div>
      </div>
    </div>
  );
}
