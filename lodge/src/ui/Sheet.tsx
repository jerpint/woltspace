// The bottom sheet: half the screen when it opens, nearly all of it for more. It follows your finger: up grows it to
// tall, down from tall brings it back to half, down from half slides it away. What's inside scrolls.
// On a wide screen it is a centred dialog instead. `head` stays put above the scroller; both get `bye` (close with
// the slide-out). Moved here from Profile.tsx so every card can share it (ui/README.md).
// `size`: where it opens on a phone, "half" (the default) or "tall" (for a long list or a form). `width`: the dialog's
// width on a wide screen; "fit" (with `still` only) is as tall as what is in it, up to 85% of its layer. `head` left out: just the grabber. `bare`: no head and no scroller of the sheet's own; the
// children fill it (a sheet with its own header, list and footer).
// `still`: no drag and no slide-out, it opens and closes at once, as the hand-written sheets did. It exists only to move
// those sheets here without changing them on a phone: to delete when the phone behaviour is unified.
import { useRef, useState, type ReactNode } from "react";

export function Sheet({
  label,
  onClose,
  head,
  children,
  z,
  size = "half",
  width = 560,
  bare,
  still,
}: {
  label: string;
  onClose: () => void;
  head?: (bye: () => void) => ReactNode;
  children: (bye: () => void) => ReactNode;
  z?: number | string; // default: just above the sheet layer, so a card opens over a sheet below it
  size?: "half" | "tall" | "fit";
  width?: number;
  bare?: boolean;
  still?: boolean;
}) {
  const panel = useRef<HTMLDivElement>(null),
    body = useRef<HTMLDivElement>(null);
  const [tall, setTall] = useState(size === "tall");
  const short = () => Math.max(340, window.innerHeight * 0.46),
    full = () => window.innerHeight * 0.92;
  const drag = useRef<{
    y: number;
    t: number;
    dy: number;
    on: boolean;
    inBody: boolean;
    base: number;
    down: boolean;
    ly: number;
    lt: number;
    v: number;
  } | null>(null);
  const bye = () => {
    if (still) {
      onClose();
      return;
    }
    const p = panel.current;
    if (p) {
      p.style.transition = "transform .2s cubic-bezier(.2,.8,.2,1)";
      p.style.transform = "translateY(100%)";
    }
    setTimeout(onClose, 180);
  };
  const settle = (toTall: boolean) => {
    const p = panel.current;
    if (!p) return;
    p.style.transition = "transform .3s cubic-bezier(.25,1.3,.45,1), height .35s cubic-bezier(.25,1.2,.45,1)";
    p.style.transform = "";
    p.style.height = `${toTall ? full() : short()}px`;
    setTall(toTall);
  };
  const swipe = {
    onTouchStart: (e: React.TouchEvent) => {
      drag.current = {
        y: e.touches[0].clientY,
        t: performance.now(),
        dy: 0,
        on: false,
        base: tall ? full() : short(),
        down: false,
        ly: e.touches[0].clientY,
        lt: performance.now(),
        v: 0,
        inBody: !!body.current?.contains(e.target as Node),
      };
    },
    onTouchMove: (e: React.TouchEvent) => {
      const d = drag.current,
        p = panel.current;
      if (!d || !p) return;
      d.dy = e.touches[0].clientY - d.y;
      if (!d.on) {
        if (Math.abs(d.dy) < 6) return;
        const b = body.current,
          canScroll = !!b && b.scrollHeight > b.clientHeight;
        // tall: the list scrolls as usual, and only a pull down from its top moves the card. Half height: up grows it first.
        if (d.inBody && ((d.dy > 0 && (b?.scrollTop || 0) > 0) || (tall && d.dy < 0 && canScroll))) {
          drag.current = null;
          return;
        }
        d.on = true;
        d.down = d.dy > 0;
        d.y = e.touches[0].clientY;
        d.dy = 0;
      }
      const now = performance.now(),
        y = e.touches[0].clientY;
      d.v = (y - d.ly) / Math.max(1, now - d.lt);
      d.ly = y;
      d.lt = now; // speed at the end, for a flick
      p.style.transition = "none";
      const h = d.base - d.dy,
        top = full();
      if (h >= short() || tall) {
        p.style.transform = "";
        p.style.height = `${h > top ? top + (h - top) * 0.3 : Math.max(short(), h)}px`;
      } // past tall it gets heavier
      else {
        p.style.height = `${short()}px`;
        p.style.transform = `translateY(${short() - h}px)`;
      } // below half: on its way out
    },
    onTouchEnd: () => {
      const d = drag.current;
      drag.current = null;
      if (!d?.on) return;
      // a swipe that started down never grows the card: down and back up just settles where it was
      const v = d.v,
        flickDown = v > 0.5 && d.dy > 20,
        flickUp = v < -0.5 && d.dy < -20;
      if (!tall) {
        if (!d.down && (d.dy < -60 || flickUp)) settle(true);
        else if (d.dy > 90 || flickDown) bye();
        else settle(false);
      } else settle(!(d.dy > 80 || flickDown));
    },
  };
  const wide = typeof window !== "undefined" && window.matchMedia("(min-width: 900px)").matches;
  return (
    <div
      className={`absolute inset-0 ${wide ? "grid place-items-center" : ""}`}
      style={{ zIndex: z ?? "calc(var(--z-index-sheet) + 10)" }}
    >
      <div
        onClick={bye}
        className={`absolute inset-0 animate-[fadein_.15s_ease-out] ${wide ? "bg-scrim-deep backdrop-blur-[3px]" : "bg-scrim"}`}
      />
      <div
        ref={panel}
        {...(wide || still ? {} : swipe)}
        role="dialog"
        aria-label={label}
        style={
          wide
            ? { maxHeight: "84vh", height: size === "tall" ? "84vh" : undefined, width: `min(${width}px, 92vw)` }
            : size === "fit"
              ? { maxHeight: "85%" }
              : { height: size === "tall" ? "92%" : "max(340px, 46dvh)" }
        }
        className={
          wide
            ? "relative flex flex-col bg-paper rounded-frame shadow-dialog animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)] overflow-hidden"
            : "absolute inset-x-0 bottom-0 max-w-[640px] mx-auto flex flex-col bg-paper rounded-t-sheet shadow-sheet animate-[rise_.22s_cubic-bezier(.2,.8,.2,1)] overflow-hidden"
        }
      >
        {bare ? (
          children(bye)
        ) : (
          <>
            {(
              head ||
              (() => (
                <div className="pt-2">
                  <Grabber />
                </div>
              ))
            )(bye)}
            <div
              ref={body}
              className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-4 pb-[max(16px,env(safe-area-inset-bottom))]"
            >
              {children(bye)}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

// the little bar at the top of a sheet that says "pull me" (none on a wide screen)
export function Grabber() {
  const wide = typeof window !== "undefined" && window.matchMedia("(min-width: 900px)").matches;
  return wide ? <div className="h-2" /> : <div className="w-10 h-[5px] rounded-full bg-line mx-auto mb-2" />;
}
