// LiveWolt: a wolt that is alive in its tab. commie's piece of the Lodge Phone dock (concept 2 of lodge-sprites/mocks.html).
//
// The body is the sprite the phone already draws (woltSprite: the creature with its hat from the Hat Shop), so every
// creature the phone knows works. Behind it, a small window that wobbles slowly (a moving mask, after PixiJS's
// "mask animation" example, done in CSS), different for each state:
//   working  the window in the wolt's own colour, light rays turning inside, the wolt breathing
//   waiting  the same window in amber, the rays glowing in and out (not turning), the window swelling softly: your turn
//   resting  the window in night blue, soft rings breathing slowly outward, the wolt breathing slow and deep
//   idle     no window, still
// New messages: a small round count on the wolt's top-left corner.
// Cost: no JS per frame and no canvas, only transform/opacity/clip-path keyframes. It pauses when out of view
// (IntersectionObserver) or when the page is hidden, and stops moving for prefers-reduced-motion.
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { woltSprite } from "./sprites";
import { worn } from "./hats";
import "./LiveWolt.css";

export type LiveState = "working" | "waiting" | "resting" | "idle";

export function LiveWolt({
  wolt,
  creature,
  state,
  size = 30,
  hat,
  title,
  color,
  unread = 0,
}: {
  wolt: string;
  creature?: string;
  state: LiveState;
  size?: number;
  hat?: string;
  title?: string;
  color?: string;
  unread?: number;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const [off, setOff] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let seen = true;
    const sync = () => setOff(!seen || document.hidden);
    const io = new IntersectionObserver(([e]) => {
      seen = e.isIntersecting;
      sync();
    });
    io.observe(el);
    document.addEventListener("visibilitychange", sync);
    return () => {
      io.disconnect();
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);
  const src = woltSprite(creature || "raccoon", hat ?? worn.wolts[wolt]);
  const style = { width: size, height: size, "--c": color } as CSSProperties;
  return (
    <span
      ref={ref}
      className={`lw lw-${state}`}
      data-off={off || undefined}
      style={style}
      title={title}
      aria-hidden={!title}
    >
      {state !== "idle" && (
        <i className="lw-win">
          <i className="lw-rays" />
        </i>
      )}
      <img src={src} alt="" className="lw-body pixel" draggable={false} />
      {unread > 0 && <i className="lw-badge">{unread > 9 ? "9+" : unread}</i>}
    </span>
  );
}

// A group chat's tab: its wolts side by side, a little overlapped, each alive on its own (working or not), then "+N".
// The count sits on the first one.
export function LiveGroup({
  wolts,
  size = 24,
  most = 3,
  unread = 0,
}: {
  wolts: { wolt: string; creature?: string; color?: string; working?: boolean }[];
  size?: number;
  most?: number;
  unread?: number;
}) {
  const shown = wolts.slice(0, most),
    more = wolts.length - shown.length;
  return (
    <span className="lw-group">
      {shown.map((w, i) => (
        <LiveWolt
          key={w.wolt}
          wolt={w.wolt}
          creature={w.creature}
          color={w.color}
          size={size}
          state={w.working ? "working" : "idle"}
          unread={i === 0 ? unread : 0}
        />
      ))}
      {more > 0 && <span className="lw-more">+{more}</span>}
    </span>
  );
}
