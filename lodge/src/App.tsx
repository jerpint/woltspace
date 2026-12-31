// shellphone, our own page. Same room, same look as the classic page, but every piece is ours to change.
import { IconButton } from "./ui/Button";
import { becomeGuest, needsName, relayKeyMissing, relayRoom, onRelayState, type PipeState } from "./relay";
import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import { Composer, moveDraft } from "./Composer";
import { markSentMotion } from "./sentMotion";
import { phoneMotion } from "./motionStyle";
import { sendHandoff } from "./sendHandoff";
import { Listening, type Recording } from "./Listening";
import { Message, type Ctx, woltColor, woltFace, roomWolts } from "./Message";
import {
  type ChatTarget,
  type FileInfo,
  postChatFiles,
  postChatMessage,
  postChatVoice,
  say,
  send,
  useRoom,
  type Msg,
  type PageOrigin,
  woltName,
} from "./room";
import { buildSessionStream, replyCount, SessionContextBar, shortSession } from "./SessionStream";
import { drop, keep, waiting, type Outgoing } from "./outbox";
import { iosApp } from "./iosApp";
import { withNewChats } from "./newChats";
import { woltAvatar } from "./sprites";
import { WorkingLore } from "./WorkingLore";
import { PeekWindow } from "./PeekWindow";
import { FitRow } from "./FitRow";
import { Press } from "./ui/Press";
import { DOCK_MIN, MEDIUM_MIN, place as placeOf, terminalFor, type From } from "./opener";
import { setSide, useSide } from "./side";
import type { Shown } from "./Dock";
import { wear, worn } from "./hats";
import { WoltStrip, type Who } from "./WoltStrip";
import { Covered } from "./useTick";
import { Sidebar } from "./Sidebar";
import { LinkModal, roomInvite } from "./InviteModal";
import { Profile, SessionSheet } from "./Profile";
import { appLink } from "./apps";
import { AppsSheet } from "./Tray";
import { WolvesSheet } from "./Wolves";
import { AddAgentSheet } from "./AddAgent";
import { ToSheet } from "./NewChat";
import { chatsByWolt, type Chat } from "./Home";
import { SessionsList } from "./SessionsList";
import {
  ChatContinuationFooter,
  ChatSessionBar,
  ChatStatusFooter,
  isReadOnlyChat,
  type ConflictDraft,
} from "./ChatSessionBar";
import { NewSessionModelSheet } from "./NewSessionModelSheet";
import { openSessionChat } from "./sessionsApi";
import { GroupSeatsBar } from "./GroupSeatsBar";
import { GROUP_SEATS_EVENT } from "./lodgeCommands";
import { cleanPreview, pickPreferredWoltChat } from "./sessionsListModel";
import { SessionDividerPill } from "./UnifiedChatControls";
import type { UnifiedMsgMeta } from "./unifiedChats";
import { UnifiedWoltView } from "./UnifiedWoltView";
import { closeLodgeMap, LodgeMap, openLodgeMap } from "./LodgeMap";
import {
  ChatTabs,
  DeskList,
  LodgeHome,
  Rail,
  SiteView,
  TrayTabs,
  TrustedSite,
  WoltsPage,
  deskOrder,
  type Spot,
} from "./Lodge";
import { joinRunning, sayHello } from "./tend";
import { starterWolt } from "./Welcome";
import {
  ThreadFooter,
  threadColor,
  threadTitle,
  threadWallpaper,
  nameChats,
  named,
  unread,
  rootFresh,
  useSeen,
} from "./Threads";
import { Menu } from "./Menu";
import { LodgeSettings } from "./LodgeSettings";
import { useLook } from "./look";
import { elsewhere, framesOwn, wrapper } from "./Sealed";
import { PageViewer } from "./Page";
import opening from "./opening.png";
import { roomPages } from "./roomPages";
import { ShareButton } from "./Share";
import { Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, PanelRight } from "lucide-react";
const Dock = lazy(() => import("./Dock")); // the dock (dockview): its library loads only on a wide screen
import { usePush } from "./push";

// iPhone Safari doesn't shrink the page for the keyboard, so size the app to the part of the screen still visible.
function useFit() {
  useEffect(() => {
    // the keyboard is only up while a text box has focus; otherwise the whole screen is ours (iOS sometimes misses the
    // resize when the keyboard goes away and leaves its height empty, so don't trust the last size then)
    const typing = () => !!document.activeElement?.matches("textarea, input:not([type=file]), [contenteditable]");
    const fit = () => {
      document.documentElement.style.setProperty(
        "--vh",
        window.visualViewport && typing() ? Math.round(visualViewport!.height) + "px" : "100dvh",
      );
      window.scrollTo(0, 0);
    };
    const settle = () => {
      fit();
      for (const ms of [100, 350, 700]) setTimeout(fit, ms);
    }; // again as the keyboard finishes moving
    const pin = () => window.scrollTo(0, 0); // Safari slides the page while you type: put it back, without resizing anything
    fit();
    visualViewport?.addEventListener("resize", fit);
    visualViewport?.addEventListener("scroll", pin);
    document.addEventListener("focusin", settle);
    document.addEventListener("focusout", settle);
    document.addEventListener("visibilitychange", settle);
    return () => {
      visualViewport?.removeEventListener("resize", fit);
      visualViewport?.removeEventListener("scroll", pin);
      document.removeEventListener("focusin", settle);
      document.removeEventListener("focusout", settle);
      document.removeEventListener("visibilitychange", settle);
    };
  }, []);
}

// Who's working: a fixed one-line slot under the last message, wolts side by side, chewing on a line of lore.
// A wolt its connector can't reach shows that instead: its messages wait, in order, and arrive once it's back.
function Gnaw({
  ctx,
  working,
  away = {},
  place,
  last,
}: {
  ctx: Ctx;
  working: Record<string, unknown>;
  away?: Record<string, number>;
  place: string;
  last?: Msg;
}) {
  const reduced = useReducedMotion();
  const [handoff, setHandoff] = useState<"sending" | "sent" | "">("");
  const pendingId = useRef("");
  useEffect(() => {
    const next = sendHandoff(pendingId.current, last?.draft ? undefined : last, ctx.me); // nothing said yet in a new chat: nothing sending
    pendingId.current = next.pendingId;
    setHandoff(next.phase);
    if (!next.phase) return;
    const t = window.setTimeout(() => setHandoff(""), next.phase === "sent" ? phoneMotion.sentNoticeMs : 30_000);
    return () => clearTimeout(t);
  }, [place, ctx.me, last?.id, last?.cid, last?.kind, last?.email, last?.pending, last?.failed, last?.draft]);
  const starting = !!ctx.freshChat?.(place) && last?.id === place && last?.kind === "human" && !!handoff;
  const here = ctx.busy ? ctx.busy(place) : ctx.wolts.filter((w) => working[w.wolt]); // working in this feed only
  const on = ctx.wolts.filter((w) => here.includes(w) || away[w.wolt]);
  const showHandoff = Boolean((starting || !on.length) && handoff);
  const showWorking = Boolean(!starting && on.length);
  if (ctx.compact && !showHandoff && !showWorking) {
    return <div className="h-2" aria-live="polite" />;
  }
  return (
    <div
      className={`flex items-center gap-1.5 px-3 overflow-hidden ${ctx.compact ? "min-h-10 py-1.5" : "h-[52px] pt-3 pb-2"}`}
      aria-live="polite"
    >
      {(starting || !on.length) && handoff && (
        <motion.span
          key={handoff}
          initial={reduced ? false : { opacity: 0, y: phoneMotion.statusRise }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: reduced ? 0 : phoneMotion.statusDuration }}
          className="flex items-center gap-1.5 px-2.5 py-1 bg-panel border border-line rounded-lg font-mono text-xs text-dim"
        >
          {handoff === "sent" && !starting && (
            <motion.span
              aria-hidden="true"
              initial={reduced ? false : { scale: 0.65, rotate: -15 }}
              animate={{ scale: 1, rotate: 0 }}
              transition={reduced ? { duration: 0 } : phoneMotion.spring}
              className="inline-flex text-acc"
            >
              <Check size={14} />
            </motion.span>
          )}
          {handoff === "sending" || starting ? "Sending…" : "Sent"}
        </motion.span>
      )}
      {!starting &&
        on.map((w) => {
          // as wide as its line says (FitRow); a tap peeks at the wolt's terminal where the page can frame it, else opens it
          const go = ctx.openTerminal?.(place, w.wolt); // the map's popup opens it its own way
          const peek = go && ctx.peek?.(place, w.wolt, go);
          const open = peek ?? go;
          const cls =
            "gnaw-row flex-1 min-w-0 flex items-center gap-1.5 pl-[3px] pr-[9px] py-[3px] bg-panel-glass border border-line rounded-lg font-mono font-semibold text-xs text-left whitespace-nowrap no-underline";
          const row = open ? (
            <Press
              press="none"
              data-tap
              onClick={(e) => (peek ? peek(e.currentTarget) : go?.())}
              title={`${w.display_name || w.wolt}'s terminal`}
              aria-label={`${w.display_name || w.wolt} is working: ${peek ? "peek at" : "open"} its terminal`}
              className={`${cls} cursor-pointer hover:border-acc`}
            >
              <WorkingLore wolt={w.wolt} name={w.display_name} creature={w.creature} away={!!away[w.wolt]} />
            </Press>
          ) : (
            <div className={cls}>
              <WorkingLore wolt={w.wolt} name={w.display_name} creature={w.creature} away={!!away[w.wolt]} />
            </div>
          );
          return <FitRow key={w.wolt}>{row}</FitRow>;
        })}
    </div>
  );
}

// Pictures full screen, like WhatsApp: swipe left and right through the ones sent together ("2 / 3" up top).
// Always a way out: the ✕ (dark, so it shows on any picture), a tap, a swipe down, or Escape. A double tap zooms in.
type Zoomer = { toggle: (x: number, y: number) => void; reset: () => void };

// One picture you can pinch, pan and double-tap, like any picture on the web. The page itself never zooms (the room
// would jump around), so the viewer does it: two fingers zoom around where they are, one finger moves a zoomed picture.
function Zoomable({
  src,
  bind,
  onZoom,
}: {
  src: string;
  bind: (z: Zoomer | null) => void;
  onZoom: (on: boolean) => void;
}) {
  const box = useRef<HTMLDivElement>(null),
    img = useRef<HTMLImageElement>(null);
  const s = useRef({ k: 1, x: 0, y: 0 });
  const g = useRef<{ d: number; k: number; mx: number; my: number; x: number; y: number } | null>(null);
  const last = useRef<{ x: number; y: number } | null>(null);
  const said = useRef(onZoom);
  said.current = onZoom;
  const center = () => {
    const r = box.current!.getBoundingClientRect();
    return { cx: r.left + r.width / 2, cy: r.top + r.height / 2, W: r.width, H: r.height };
  };
  const draw = (anim = false) => {
    const el = img.current;
    if (!el) return;
    el.style.transition = anim ? "transform .22s cubic-bezier(.2,.8,.2,1)" : "none";
    el.style.transform = `translate(${s.current.x}px, ${s.current.y}px) scale(${s.current.k})`;
    said.current(s.current.k > 1.02);
  };
  // zoom to k around the screen point (fx, fy), keeping what's under it in place
  const zoomAt = (k: number, fx: number, fy: number, from = s.current) => {
    const { cx, cy } = center();
    k = Math.min(6, Math.max(1, k));
    const ux = (fx - cx - from.x) / from.k,
      uy = (fy - cy - from.y) / from.k;
    s.current = { k, x: fx - cx - k * ux, y: fy - cy - k * uy };
  };
  // a zoomed picture can't be pushed off screen; back at 1x it sits in the middle again
  const settle = () => {
    const el = img.current;
    if (!el) return;
    const { W, H } = center(),
      { k } = s.current;
    if (k < 1.05) {
      s.current = { k: 1, x: 0, y: 0 };
      return draw(true);
    }
    const mx = Math.max(0, (el.offsetWidth * k - W) / 2),
      my = Math.max(0, (el.offsetHeight * k - H) / 2);
    s.current.x = Math.max(-mx, Math.min(mx, s.current.x));
    s.current.y = Math.max(-my, Math.min(my, s.current.y));
    draw(true);
  };
  useEffect(() => {
    bind({
      toggle: (x, y) => {
        if (s.current.k > 1.02) s.current = { k: 1, x: 0, y: 0 };
        else zoomAt(2.5, x, y);
        settle();
      },
      reset: () => {
        s.current = { k: 1, x: 0, y: 0 };
        draw();
      },
    });
    return () => bind(null);
  }, []);
  useEffect(() => {
    const el = box.current!;
    const pts = (e: TouchEvent) => [...e.touches].map((t) => ({ x: t.clientX, y: t.clientY }));
    const start = (e: TouchEvent) => {
      const p = pts(e);
      if (p.length === 2) {
        e.preventDefault();
        g.current = {
          d: Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y),
          k: s.current.k,
          mx: (p[0].x + p[1].x) / 2,
          my: (p[0].y + p[1].y) / 2,
          x: s.current.x,
          y: s.current.y,
        };
      }
      last.current = p.length === 1 ? p[0] : null;
    };
    const move = (e: TouchEvent) => {
      const p = pts(e);
      if (p.length === 2 && g.current) {
        e.preventDefault();
        const G = g.current,
          d = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y),
          mx = (p[0].x + p[1].x) / 2,
          my = (p[0].y + p[1].y) / 2;
        zoomAt((G.k * d) / G.d, G.mx, G.my, { k: G.k, x: G.x, y: G.y });
        s.current.x += mx - G.mx;
        s.current.y += my - G.my; // the fingers carry the picture as they go
        draw();
      } else if (p.length === 1 && s.current.k > 1.02 && last.current) {
        e.preventDefault(); // zoomed in: one finger moves the picture, not the carousel
        s.current.x += p[0].x - last.current.x;
        s.current.y += p[0].y - last.current.y;
        last.current = p[0];
        draw();
      }
    };
    const end = (e: TouchEvent) => {
      if (e.touches.length < 2) g.current = null;
      last.current = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
      if (!e.touches.length) settle();
    };
    // a trackpad pinch arrives as a wheel with ctrl held; a plain wheel moves a zoomed picture
    const wheel = (e: WheelEvent) => {
      if (e.ctrlKey) {
        e.preventDefault();
        zoomAt(s.current.k * Math.exp(-e.deltaY / 100), e.clientX, e.clientY);
        draw();
        clearTimeout(wt);
        wt = window.setTimeout(settle, 150);
      } else if (s.current.k > 1.02) {
        e.preventDefault();
        s.current.x -= e.deltaX;
        s.current.y -= e.deltaY;
        draw();
        clearTimeout(wt);
        wt = window.setTimeout(settle, 150);
      }
    };
    let wt = 0;
    const no = (e: Event) => e.preventDefault(); // Safari's own page pinch
    el.addEventListener("touchstart", start, { passive: false });
    el.addEventListener("touchmove", move, { passive: false });
    el.addEventListener("touchend", end);
    el.addEventListener("touchcancel", end);
    el.addEventListener("wheel", wheel, { passive: false });
    el.addEventListener("gesturestart", no);
    el.addEventListener("gesturechange", no);
    return () => {
      el.removeEventListener("touchstart", start);
      el.removeEventListener("touchmove", move);
      el.removeEventListener("touchend", end);
      el.removeEventListener("touchcancel", end);
      el.removeEventListener("wheel", wheel);
      el.removeEventListener("gesturestart", no);
      el.removeEventListener("gesturechange", no);
    };
  }, []);
  return (
    <div ref={box} className="flex-none w-full h-full grid place-items-center snap-center snap-always overflow-hidden">
      <img
        ref={img}
        src={src}
        alt=""
        draggable={false}
        className="max-w-[94vw] max-h-[86dvh] object-contain rounded-md will-change-transform select-none"
        style={{ transformOrigin: "50% 50%" }}
      />
    </div>
  );
}

function Viewer({ urls, names, at, close }: { urls: string[]; names?: string[]; at: number; close: () => void }) {
  const [zoomed, setZoomed] = useState(false),
    [i, setI] = useState(at);
  const strip = useRef<HTMLDivElement>(null),
    tap = useRef(0),
    lastTap = useRef(0),
    from = useRef<{ x: number; y: number } | null>(null);
  const zoomers = useRef<Record<number, Zoomer | null>>({});
  const go = (to: number) => {
    const s = strip.current;
    if (s) s.scrollTo({ left: Math.max(0, Math.min(urls.length - 1, to)) * s.clientWidth, behavior: "smooth" });
  };
  useLayoutEffect(() => {
    const s = strip.current;
    if (s) s.scrollLeft = i * s.clientWidth;
  }, []); // opens on the picture you tapped
  useEffect(() => {
    for (const [j, z] of Object.entries(zoomers.current)) if (+j !== i) z?.reset();
  }, [i]); // the others back to 1x
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      if (e.key === "ArrowRight") go(i + 1);
      if (e.key === "ArrowLeft") go(i - 1);
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [i]);
  const btn =
    "fixed w-11 h-11 grid place-items-center rounded-full bg-viewer-button border-2 border-white text-white text-xl cursor-pointer shadow-[0_2px_8px_#0008]";
  return (
    <div
      className="fixed inset-0 z-viewer bg-viewer"
      // one tap closes (unless zoomed in), two quick taps zoom in where you tapped, or back out
      onClick={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        clearTimeout(tap.current);
        if (Date.now() - lastTap.current < 300) {
          lastTap.current = 0;
          zoomers.current[i]?.toggle(e.clientX, e.clientY);
          return;
        }
        lastTap.current = Date.now();
        if (!zoomed) tap.current = window.setTimeout(close, 300);
      }}
      onTouchStart={(e) => {
        from.current = e.touches.length === 1 ? { x: e.touches[0].clientX, y: e.touches[0].clientY } : null;
      }}
      onTouchEnd={(e) => {
        const f = from.current,
          t = e.changedTouches[0];
        from.current = null;
        if (f && !zoomed && t.clientY - f.y > 80 && Math.abs(t.clientX - f.x) < 60) close();
      }}
    >
      <div
        ref={strip}
        onScroll={(e) => setI(Math.round(e.currentTarget.scrollLeft / e.currentTarget.clientWidth))}
        className={`w-full h-full flex ${zoomed ? "overflow-hidden" : "overflow-x-auto"} snap-x snap-mandatory overscroll-contain [scrollbar-width:none] [&::-webkit-scrollbar]:hidden`}
        style={{ touchAction: zoomed ? "none" : "pan-x" }}
      >
        {urls.map((u, j) => (
          <Zoomable
            key={u}
            src={u}
            bind={(z) => {
              zoomers.current[j] = z;
            }}
            onZoom={setZoomed}
          />
        ))}
      </div>
      {urls.length > 1 && (
        <>
          <div className="fixed top-[calc(22px+env(safe-area-inset-top))] left-0 right-0 text-center font-mono text-sm text-white pointer-events-none">
            {i + 1} / {urls.length}
          </div>
          <div className="fixed bottom-[calc(18px+env(safe-area-inset-bottom))] left-0 right-0 flex justify-center gap-1.5 pointer-events-none">
            {urls.map((u, j) => (
              <i key={u} className={`w-1.5 h-1.5 rounded-full ${j === i ? "bg-white" : "bg-[#fff6]"}`} />
            ))}
          </div>
          {!zoomed && i > 0 && (
            <button
              type="button"
              aria-label="Previous"
              onClick={() => go(i - 1)}
              className={btn + " left-3 top-1/2 -translate-y-1/2 hidden sm:grid"}
            >
              ‹
            </button>
          )}
          {!zoomed && i < urls.length - 1 && (
            <button
              type="button"
              aria-label="Next"
              onClick={() => go(i + 1)}
              className={btn + " right-3 top-1/2 -translate-y-1/2 hidden sm:grid"}
            >
              ›
            </button>
          )}
        </>
      )}
      <button
        type="button"
        aria-label="Close"
        onClick={close}
        className={btn + " top-[calc(12px+env(safe-area-inset-top))] right-3"}
      >
        ✕
      </button>
      {!zoomed && (
        <ShareButton
          key={urls[i]}
          url={urls[i]}
          name={names?.[i]}
          className="fixed top-[calc(12px+env(safe-area-inset-top))] left-3 h-11 min-w-11 bg-viewer-button border-2 border-white text-white shadow-[0_2px_8px_#0008]"
        />
      )}
    </div>
  );
}

// Humans mode: one stretch of agents' messages. Folded, it is a thin rule across the chat (who, how many, a chevron);
// open, the same rule sits above it and a second one closes it. The stretch slides shut under its rule.
function AgentRun({
  id,
  msgs,
  ctx,
  on,
  shown,
  lit,
  toggle,
  children,
}: {
  id: string;
  msgs: Msg[];
  ctx: Ctx;
  on: boolean;
  shown: boolean;
  lit: boolean;
  toggle: (at: Element) => void;
  children: React.ReactNode;
}) {
  const names = [...new Set(msgs.map((m) => m.wolt).filter(Boolean))] as string[],
    n = msgs.length;
  const label = !names.length
    ? "the room"
    : names.length < 3
      ? names.join(" and ")
      : `${names[0]}, ${names[1]} and ${names.length - 2} more`;
  const line = `flex-1 h-px transition-colors duration-700 ${lit ? "bg-acc" : "bg-line"}`;
  return (
    <div data-run={id} data-shown={shown ? "" : undefined}>
      {on && (
        <div data-rule className="px-3 md:px-5 mt-2.5">
          <button
            type="button"
            data-tap
            aria-expanded={shown}
            aria-label={`${shown ? "Hide" : "Show"} ${n} ${n === 1 ? "message" : "messages"} from ${label}`}
            onClick={(e) => toggle(e.currentTarget.parentElement!)}
            className="w-full flex items-center gap-2 border-0 bg-transparent p-0 py-0.5 cursor-pointer text-note text-dim"
          >
            <i className={line} />
            <span className="flex flex-none">
              {names.slice(0, 3).map((w, i) => (
                <img
                  key={w}
                  src={woltFace(w, ctx.wolts.find((x) => x.wolt === w)?.creature)}
                  alt=""
                  className={`pixel w-5 h-5 rounded-full bg-panel ring-1 ring-line ${i ? "-ml-1.5" : ""}`}
                />
              ))}
            </span>
            <span className={`flex-none transition-colors duration-700 ${lit ? "text-acc" : ""}`}>
              {label} ·{" "}
              <b className={`font-semibold ${lit ? "" : "text-ink"}`}>
                {n} {n === 1 ? "message" : "messages"}
              </b>
            </span>
            <ChevronRight
              size={16}
              className={`flex-none -ml-1 text-acc transition-transform duration-300 ${shown ? "rotate-90" : ""}`}
            />
            <i className={line} />
          </button>
        </div>
      )}
      <div
        className="grid transition-[grid-template-rows,opacity] duration-300 ease-out motion-reduce:transition-none"
        style={{ gridTemplateRows: shown ? "1fr" : "0fr", opacity: shown ? 1 : 0 }}
      >
        <div className="min-h-0 overflow-hidden" inert={!shown}>
          {children}
          {on && (
            <div className="px-3 md:px-5 mt-2">
              <button
                type="button"
                data-tap
                aria-label={`Hide these ${n} messages`}
                onClick={(e) => toggle(e.currentTarget)}
                className="w-full flex items-center gap-2 border-0 bg-transparent p-0 py-0.5 cursor-pointer text-small text-dim"
              >
                <i className="flex-1 h-px bg-line" />
                <span className="flex-none">
                  end of {n} agent {n === 1 ? "message" : "messages"}
                </span>
                <ChevronUp size={16} className="flex-none -ml-1 text-acc" />
                <i className="flex-1 h-px bg-line" />
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// A list of messages that stays at the bottom while you're there, and leaves you alone if you scrolled up to read.
// Used for the main chat and for a thread alike.
const FEED_FIRST = 60,
  FEED_MORE = 120; // how many of a chat's messages are drawn when it opens, and how many more each time you read back up
// A chat as it shows wherever it is open (the dock's chat tab, the dock map's popup, the phone's chat sheet): its
// messages, or its terminal when that face is on, framed only where the lodge lets this page frame it (Dock.tsx).
// Each place keeps its own header and its message box; this is the body they share.
export function ChatView({
  list,
  ctx,
  state,
  place,
  stick,
  need,
  terminal,
  replies,
  seen,
  open,
  divider,
  branches,
  header,
  unifiedMeta,
  targetThreadId,
  onPickSession,
}: {
  list: Msg[];
  ctx: Ctx;
  state: { working?: Record<string, unknown>; unreachable?: Record<string, number> };
  place: string;
  stick: React.MutableRefObject<(on?: boolean) => void>;
  need?: string;
  terminal?: Terminal;
  replies?: Map<string, Msg[]>;
  seen?: Record<string, number>;
  open?: (id: string) => void;
  divider?: number;
  branches?: Set<string>;
  header?: React.ReactNode;
  unifiedMeta?: Map<string, UnifiedMsgMeta>;
  targetThreadId?: string;
  onPickSession?: (chatId: string) => void;
}) {
  const feed = (
    <Feed
      list={list}
      ctx={ctx}
      working={state.working || {}}
      away={state.unreachable}
      replies={replies}
      seen={seen}
      open={open}
      divider={divider}
      branches={branches}
      stick={stick}
      place={place}
      need={need}
      unifiedMeta={unifiedMeta}
      targetThreadId={targetThreadId}
      onPickSession={onPickSession}
    />
  );
  if (!terminal)
    return header ? (
      <div className="flex-1 min-h-0 min-w-0 flex flex-col">
        {header}
        {feed}
      </div>
    ) : (
      feed
    );
  // both faces stay drawn, one over the other, so the switch between them is a fade and the terminal keeps its
  // connection while you read the chat
  const shown = terminal.shown !== false;
  return (
    <div className="flex-1 min-h-0 min-w-0 relative flex flex-col">
      <div
        aria-hidden={shown || undefined}
        className={`flex-1 min-h-0 flex flex-col ${FACE_FADE} ${shown ? "opacity-0 invisible" : "opacity-100"}`}
      >
        {header}
        {feed}
      </div>
      <TerminalFrame url={terminal.url} wolt={terminal.wolt} shown={shown} onLink={terminal.onLink} />
    </div>
  );
}
// How the framed terminal's connection stands, as its own page says it: beside the switch in a chat tab, in the bar over a terminal on a phone.
// bare: the word alone, where a dot elsewhere already carries the colour (a phone chat's header).
export function LinkPill({ link, bare }: { link: TermLink | null; bare?: boolean }) {
  if (!link) return null;
  const tone =
    link.state === "connected"
      ? "bg-working/15 text-working-ink"
      : link.state === "connecting"
        ? "bg-waiting/20 text-waiting-ink"
        : "bg-acc-tab text-acc";
  const dot = link.state === "connected" ? "bg-working" : link.state === "connecting" ? "bg-waiting" : "bg-acc";
  return (
    <span
      role={bare ? undefined : "status"}
      className={`flex-none inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full font-mono text-caption uppercase tracking-wide transition-colors duration-200 motion-reduce:transition-none ${tone}`}
    >
      {!bare && <span className={`w-1.5 h-1.5 rounded-full ${dot}`} />}
      {link.text}
    </span>
  );
}
// A terminal over the whole page, where there is no tab to frame it in (a phone, a narrow window): a bar with the way
// back, the session and how its connection stands, and the terminal under it, as tall as what the keyboard leaves.
const TERM_HEAD = 49; // TerminalOver's top bar, in px
// A dock chat shows its terminal where the chat is now, grown by the message box, which steps aside for it.
function paneSize(row: Element) {
  const talk = row.closest("[data-talk]");
  const chat = talk && [...talk.children].find((c) => c.contains(row));
  if (!chat) return undefined;
  let tab = talk.parentElement;
  while (tab && !tab.querySelector(":scope > [data-composer]")) tab = tab.parentElement;
  const composer = tab?.querySelector(":scope > [data-composer]")?.getBoundingClientRect().height ?? 0;
  const { width, height } = chat.getBoundingClientRect();
  return width ? { w: width, h: height + composer } : undefined;
}
// `name`: whose terminal it is when it is no wolt's (the lodge's own shell); the way back is then just "Back"
function TerminalOver({ url, wolt, name, onClose }: { url: string; wolt: string; name?: string; onClose: () => void }) {
  const [link, setLink] = useState<TermLink | null>(null),
    [tall, setTall] = useState(0);
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const fit = () => setTall(Math.round(vv.height));
    fit();
    vv.addEventListener("resize", fit);
    return () => vv.removeEventListener("resize", fit);
  }, []);
  let session = "";
  try {
    session = new URL(url).searchParams.get("session") || "";
  } catch {
    /* no name */
  }
  return (
    <div
      role="dialog"
      aria-label={`${name || wolt}'s terminal`}
      className="fixed inset-x-0 top-0 flex flex-col bg-terminal animate-[fadein_.15s_ease-out]"
      style={{ height: tall ? `${tall}px` : "100dvh", zIndex: "var(--z-index-dialog)" }}
    >
      <div className="flex-none flex items-center gap-2 pl-1.5 pr-3 pb-1.5 pt-[calc(6px+env(safe-area-inset-top))] border-b border-line bg-pane-head text-ink">
        <button
          type="button"
          onClick={onClose}
          className="flex-none h-9 pl-1 pr-2.5 inline-flex items-center gap-0.5 rounded-full border-0 bg-transparent text-acc font-semibold text-ui cursor-pointer active:opacity-70"
        >
          <ChevronLeft size={20} />
          {name ? "Back" : "Chat"}
        </button>
        <b className="flex-1 min-w-0 truncate font-mono text-small text-ink-soft" title={session}>
          {name ? "terminal · the lodge's machine" : session.replace(`${wolt}-`, "").replace(/-[0-9a-f]{6}$/, "")}
        </b>
        <LinkPill link={link} />
      </div>
      <div className="flex-1 min-h-0 relative">
        <TerminalFrame url={url} wolt={wolt} shown onLink={setLink} />
      </div>
    </div>
  );
}
// A framed terminal: where it is, whose, whether it is the face showing (else it waits behind the chat), and where to
// say how its connection stands (the terminal page tells the page that frames it, when both are at one address).
export type TermLink = { state: "connected" | "connecting" | "disconnected"; text: string };
export type Terminal = { url: string; wolt: string; shown?: boolean; onLink?: (link: TermLink | null) => void };
const FACE_FADE = "transition-[opacity,visibility] duration-200 ease-out motion-reduce:transition-none";
const LINK_STATES = ["connected", "connecting", "disconnected"];
function TerminalFrame({
  url,
  wolt,
  shown,
  onLink,
}: {
  url: string;
  wolt: string;
  shown: boolean;
  onLink?: (link: TermLink | null) => void;
}) {
  const frame = useRef<HTMLIFrameElement>(null),
    tell = useRef(onLink);
  tell.current = onLink;
  useEffect(() => {
    const hear = (e: MessageEvent) => {
      if (!frame.current || e.source !== frame.current.contentWindow || e.origin !== location.origin) return;
      const d = e.data as { type?: unknown; state?: unknown; text?: unknown } | null;
      if (
        !d ||
        d.type !== "woltspace-terminal-status" ||
        typeof d.state !== "string" ||
        !LINK_STATES.includes(d.state) ||
        typeof d.text !== "string"
      )
        return;
      tell.current?.({ state: d.state as TermLink["state"], text: d.text.slice(0, 24) });
    };
    addEventListener("message", hear);
    return () => {
      removeEventListener("message", hear);
      tell.current?.(null);
    };
  }, [url]);
  useEffect(() => {
    if (shown) frame.current?.focus();
  }, [shown, url]); // on the terminal's face, you type into the terminal
  return (
    <div
      aria-hidden={!shown || undefined}
      className={`absolute inset-0 ${FACE_FADE} ${shown ? "opacity-100" : "opacity-0 invisible"}`}
    >
      <iframe
        ref={frame}
        key={url}
        src={url}
        title={`${wolt}'s terminal`}
        sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"
        referrerPolicy="no-referrer"
        allow="clipboard-read; clipboard-write"
        className="absolute inset-0 w-full h-full border-0 bg-terminal"
      />
    </div>
  );
}

export function Feed({
  list,
  ctx,
  working,
  away,
  replies,
  seen,
  open,
  divider,
  branches,
  stick,
  place = "",
  humans,
  flip,
  need,
  unifiedMeta,
  targetThreadId,
  onPickSession,
}: {
  list: Msg[];
  ctx: Ctx;
  working: Record<string, unknown>;
  away?: Record<string, number>;
  replies?: Map<string, Msg[]>;
  seen?: Record<string, number>;
  place?: string;
  open?: (id: string) => void;
  divider?: number;
  branches?: Set<string>;
  stick: React.MutableRefObject<(on?: boolean) => void>;
  humans?: boolean;
  flip?: React.MutableRefObject<() => void>; // humans: fold each stretch of agents' messages under a rule; flip: called just before it changes, to keep your place
  need?: string; // a message that must be drawn however old it is (the one a notification or a link points at)
  unifiedMeta?: Map<string, UnifiedMsgMeta>;
  targetThreadId?: string;
  onPickSession?: (chatId: string) => void;
}) {
  // Only the newest messages are drawn, and older ones as you read back up: a chat of hundreds of messages opened as
  // slowly as all of them took to draw, every time you came back to it. Each chat starts again from the newest.
  // Reading at the newest, the window slides with it. Once you read back up (or a jump draws an older message), it is
  // pinned to its oldest drawn message, so messages arriving below never take away what you are reading.
  const [win, setWin] = useState<{ place: string; pin?: string }>({ place });
  const pinAt = win.place === place && win.pin ? list.findIndex((m) => m.id === win.pin) : -1;
  const base = pinAt >= 0 ? pinAt : Math.max(0, list.length - FEED_FIRST);
  const needAt = need ? list.findIndex((m) => m.id === need) : -1;
  const hidden = Math.max(0, Math.min(base, needAt < 0 ? Infinity : needAt - 10));
  const drawn = hidden ? list.slice(hidden) : list;
  const earlier = () => setWin({ place, pin: list[Math.max(0, hidden - FEED_MORE)]?.id });
  useEffect(() => {
    if (hidden < base) setWin({ place, pin: list[hidden]?.id });
  }, [place, hidden, base]); // what a jump drew stays drawn
  useEffect(() => setWin((w) => (w.place === place ? w : { place })), [place]); // another chat: this one starts from its newest when you come back
  // The chat is laid out from the bottom up (column-reverse), like chat apps do: the browser itself keeps the newest
  // message in place while pictures, players and cards load, and while new messages arrive. No pinning code to fight it.
  // scrollTop is 0 at the bottom and goes negative as you read back up.
  const scroller = useRef<HTMLDivElement>(null);
  const [far, setFar] = useState(false); // scrolled well up: show the jump-to-the-bottom button
  const toBottom = (smooth = true) => scroller.current?.scrollTo({ top: 0, behavior: smooth ? "smooth" : "auto" });
  stick.current = (on = true) => {
    if (on) toBottom(false);
  }; // sending, or coming back after a while: the newest
  const pad = useRef<HTMLDivElement>(null); // quiet space under the newest message, only while it is needed to keep your place
  const following = useRef(false);
  const onScroll = () => {
    const s = scroller.current!,
      room = pad.current?.offsetHeight || 0;
    setFar(-s.scrollTop > 600);
    if (hidden && s.scrollHeight - s.clientHeight + s.scrollTop < 1500) earlier(); // nearly at the oldest drawn: draw more above (the bottom-up layout keeps your place)
    // the quiet space goes away once you have scrolled it out of sight: nothing on screen moves when it does
    if (room && !following.current && -s.scrollTop >= room) {
      pad.current!.style.height = "0px";
      s.scrollTop += room;
    }
  };
  // Humans: a chat's own view folds every stretch of agents' messages (in the lobby a tap opens the chat, nothing folds there)
  const fold = !!humans && !open;
  const [peek, setPeek] = useState<Set<string>>(() => new Set()); // the stretches opened one by one while Humans is on
  const [lit, setLit] = useState(""); // the rule that just closed lights up for a moment, so the eye lands on it
  const litTimer = useRef(0);
  useEffect(() => () => clearTimeout(litTimer.current), []);
  useEffect(() => setPeek(new Set()), [fold]);
  // Keeping your place. The chat is anchored at its bottom, so whatever folds or opens below what you are reading moves it.
  // hold(): remember the first thing on screen and where it is; follow(): for as long as the slide lasts, scroll so it stays there.
  const held = useRef<{
    el: Element;
    run: Element | null;
    want: number;
    glued: boolean;
    rule: boolean;
    agent: boolean;
  } | null>(null);
  const hold = (near?: Element | null) => {
    const s = scroller.current;
    if (!s) return;
    const top = s.getBoundingClientRect().top;
    const seen = (e: Element) =>
      e.hasAttribute("data-rule") || !e.closest("[data-run]") || e.closest("[data-run]")!.hasAttribute("data-shown");
    const el =
      near ||
      [...s.querySelectorAll("[data-mid],[data-rule]")].find(
        (e) => seen(e) && e.getBoundingClientRect().height > 0 && e.getBoundingClientRect().bottom > top + 8,
      );
    held.current = el
      ? {
          el,
          run: el.closest("[data-run]"),
          want: el.getBoundingClientRect().top, // its stretch is noted now: a rule is gone from the page once Humans is off
          glued: !near && s.scrollTop > -24 && !pad.current?.offsetHeight,
          rule: el.hasAttribute("data-rule"),
          agent: !!el.closest("[data-run]") && !el.hasAttribute("data-rule"),
        }
      : null;
  };
  const follow = (swap: boolean) => {
    const s = scroller.current,
      h = held.current;
    held.current = null;
    if (!s || !h) return;
    const top = s.getBoundingClientRect().top,
      run = h.run;
    // the switch itself: an agent's message gives its place to its rule, and a rule (gone when Humans is off) to its first message
    let el: Element | null = h.el,
      want = h.want;
    if (swap && run && (h.agent || h.rule)) {
      el = run.querySelector(fold ? "[data-rule]" : "[data-mid]");
      want = Math.max(want, top + 6);
    }
    following.current = true;
    s.style.overflowAnchor = "none"; // the browser's own scroll anchoring would pull against this
    if (pad.current) pad.current.style.height = "0px";
    const until = performance.now() + 380;
    const step = () => {
      if (h.glued) s.scrollTop = 0;
      else if (el?.isConnected) {
        const d = el.getBoundingClientRect().top - want;
        if (d > 0 && s.scrollTop + d > 0 && pad.current)
          pad.current.style.height = pad.current.offsetHeight + s.scrollTop + d + "px"; // not enough chat left below: make room
        s.scrollTop += el.getBoundingClientRect().top - want;
      }
      if (performance.now() < until) requestAnimationFrame(step);
      else {
        following.current = false;
        s.style.overflowAnchor = "";
      }
    };
    step();
  };
  if (flip) flip.current = () => hold();
  useLayoutEffect(() => follow(true), [fold]);
  // opening a chat whose newest message is taller than the screen (a slide, a long answer): start at its top, not its bottom
  const topped = useRef(""); // once per chat opened, as soon as its messages are in
  useEffect(() => {
    const s = scroller.current;
    if (!s || !place || !list.length || topped.current === place) return;
    topped.current = place;
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        const els = s.querySelectorAll("[data-mid]"),
          el = els[els.length - 1];
        if (!el || s.scrollTop < -24) return;
        const r = el.getBoundingClientRect(),
          box = s.getBoundingClientRect();
        if (r.height > box.height - 16) s.scrollTop += r.top - box.top - 8;
      }),
    );
  }, [place, list.length]);
  const toggleRun = (key: string, at?: Element | null) => {
    const s = scroller.current,
      rule = s?.querySelector(`[data-run="${key}"] [data-rule]`) || null;
    // tapped on the rule: it stays where it is. Tapped lower down (a bubble, the end line) with the rule off screen: bring the rule to the top
    const above = !!rule && !!s && rule.getBoundingClientRect().top < s.getBoundingClientRect().top;
    hold(rule);
    if (held.current && above && at !== rule) held.current.want = s!.getBoundingClientRect().top + 48;
    const closing = peek.has(key);
    setPeek((was) => {
      const now = new Set(was);
      if (!now.delete(key)) now.add(key);
      return now;
    });
    if (closing) {
      setLit(key);
      clearTimeout(litTimer.current);
      litTimer.current = window.setTimeout(() => setLit(""), 80);
    }
    requestAnimationFrame(() => follow(false));
  };
  // which stretch each agent message belongs to: a stretch is named after its first message, so it keeps its name as it grows
  const runOf = new Map<string, string>(),
    runs = new Map<string, Msg[]>();
  if (!open) {
    let key = "";
    for (const m of drawn) {
      if (m.kind === "human") {
        key = "";
        continue;
      }
      if (!key) key = m.cid || m.id;
      runOf.set(m.cid || m.id, key);
      runs.set(key, [...(runs.get(key) || []), m]);
    }
  }
  let lastDay = "",
    lastWho = "",
    lastChatId = "";
  return (
    <div className="flex-1 min-h-0 relative flex flex-col">
      <div
        ref={scroller}
        data-feed
        onScroll={onScroll}
        className="flex-1 overflow-y-auto overscroll-contain flex flex-col-reverse"
      >
        <div className="pt-1">
          {list.length === 0 && (
            <p className="text-center text-dim font-mono text-xs mt-10 px-6">
              Nobody has said anything yet. Tag a wolt with @ to bring it in.
            </p>
          )}
          {hidden > 0 && (
            <div className="text-center my-3">
              <button
                type="button"
                onClick={earlier}
                className="font-mono text-meta text-acc bg-panel border border-line rounded-lg px-2.5 py-1 cursor-pointer"
              >
                Show earlier messages
              </button>
            </div>
          )}
          {(() => {
            const rows = drawn.map((m, i) => {
              const d = new Date(m.at * 1000),
                day = d.toLocaleDateString([], { day: "numeric", month: "long" });
              const who = m.kind === "human" ? m.email! : "wolt:" + m.wolt,
                newDay = day !== lastDay;
              const meta = unifiedMeta?.get(m.cid || m.id);
              const newSession = Boolean(meta && meta.chatId !== lastChatId);
              if (meta) lastChatId = meta.chatId;
              const thread = replies?.get(m.id) || [];
              const isBranch = branches ? branches.has(m.id) : thread.length > 0;
              const canOpen = Boolean(open && !m.pending && !m.failed && (!branches || isBranch));
              const run = newDay || newSession || who !== lastWho;
              lastDay = day;
              lastWho = isBranch || thread.length || m.meta?.note ? "" : who; // a thread, or a session divider, breaks the run: the next bubble shows its name
              return {
                m,
                node: (
                  <div key={m.cid || m.id} data-mid={m.id}>
                    {newDay && (
                      <div className={`text-center ${ctx.compact ? "my-1.5" : "my-3"}`}>
                        <span className="font-mono text-meta uppercase text-dim bg-panel border border-line rounded-lg px-2.5 py-1">
                          {day}
                        </span>
                      </div>
                    )}
                    {newSession && meta && onPickSession && (
                      <SessionDividerPill
                        meta={meta}
                        targeted={meta.chatId === targetThreadId}
                        compact={ctx.compact}
                        onPick={onPickSession}
                      />
                    )}
                    {/* like Slack: tap a message to open its thread (links, players, pictures and a voice note's words keep their own tap) */}
                    <div
                      className={
                        canOpen
                          ? "cursor-pointer active:opacity-60 transition-opacity"
                          : fold && runOf.has(m.cid || m.id)
                            ? "cursor-pointer"
                            : ""
                      }
                      onClick={(e) => {
                        if (
                          (e.target as HTMLElement).closest("button,a,audio,video,img,[data-tap]") ||
                          String(window.getSelection() || "")
                        )
                          return;
                        if (canOpen && open) open(m.id);
                        else if (fold && runOf.has(m.cid || m.id))
                          toggleRun(runOf.get(m.cid || m.id)!, e.currentTarget);
                      }}
                    >
                      <Message
                        m={m}
                        ctx={ctx}
                        firstOfRun={run}
                        wallpaper={
                          isBranch && open
                            ? { ...threadWallpaper(m.id), borderColor: `${threadColor(m.id)}80` }
                            : undefined
                        }
                        footer={
                          isBranch && open ? (
                            <ThreadFooter
                              id={m.id}
                              list={thread}
                              fresh={unread(thread, seen?.[m.id], ctx.me)}
                              ctx={ctx}
                              onOpen={() => open(m.id)}
                              busy={ctx.busy?.(m.id)}
                            />
                          ) : undefined
                        }
                      />
                    </div>
                    {divider !== undefined && i + hidden === 0 && (
                      <div
                        className={`flex items-center gap-2.5 px-3.5 ${ctx.compact ? "my-1.5" : "my-3"} font-mono text-meta text-dim`}
                      >
                        <span>
                          {divider} {divider === 1 ? "reply" : "replies"}
                        </span>
                        <span className="flex-1 h-px bg-line" />
                      </div>
                    )}
                  </div>
                ),
              };
            });
            // a chat's own view: each stretch of agents' messages sits in one box that can slide shut under its rule
            const out: React.ReactNode[] = [];
            for (let i = 0; i < rows.length; i++) {
              const key = runOf.get(rows[i].m.cid || rows[i].m.id);
              if (!key) {
                out.push(rows[i].node);
                continue;
              }
              const nodes: React.ReactNode[] = [];
              while (i < rows.length && runOf.get(rows[i].m.cid || rows[i].m.id) === key) nodes.push(rows[i++].node);
              i--;
              out.push(
                <AgentRun
                  key={"run:" + key}
                  id={key}
                  msgs={runs.get(key)!}
                  ctx={ctx}
                  on={fold}
                  shown={!fold || peek.has(key)}
                  lit={lit === key}
                  toggle={(at) => toggleRun(key, at)}
                >
                  {nodes}
                </AgentRun>,
              );
            }
            return out;
          })()}
          <Gnaw ctx={ctx} working={working} away={away} place={place} last={list[list.length - 1]} />
          <div ref={pad} aria-hidden style={{ height: 0 }} />
        </div>
      </div>
      {far && (
        <button
          type="button"
          aria-label="Jump to the newest"
          onClick={() => toBottom()}
          className="absolute right-3 bottom-3 z-10 w-11 h-11 rounded-full bg-panel border border-line text-acc grid place-items-center shadow-[0_2px_10px_#18100a2e] cursor-pointer animate-[fadein_.15s_ease-out]"
        >
          <ChevronDown size={22} />
        </button>
      )}
    </div>
  );
}
// Swipes move the screen itself, frame by frame, without redrawing the chat: smooth under your finger.
// On release they glide the rest of the way, and a quick flick counts even if it was short.
type Pt = { x: number; y: number; t: number; dx: number; dir?: "x" | "y" };
const track = (s: Pt, e: React.TouchEvent) => {
  const t = e.touches[0];
  if (!s.dir && Math.hypot(t.clientX - s.x, t.clientY - s.y) > 8)
    s.dir = Math.abs(t.clientX - s.x) > Math.abs(t.clientY - s.y) ? "x" : "y";
  const v = (t.clientX - s.x - s.dx) / Math.max(1, performance.now() - s.t);
  s.dx = t.clientX - s.x;
  s.t = performance.now();
  return v; // px per ms, + to the right
};
const glide = (el: HTMLElement | null, transform: string, shadow = "") => {
  if (!el) return;
  el.style.transition = "transform .22s cubic-bezier(.2,.8,.2,1)";
  el.style.transform = transform;
  el.style.boxShadow = shadow;
};

// Leave a screen like going back on iPhone: drag from the left edge to the right. back() does the same slide for the ‹ button.
// A chat's own screen: one slim header (back on a phone, the name you can rename, how many messages, the side pane
// switch) over the chat itself.
function ThreadSheet({
  side,
  back,
  name,
  onRename,
  color,
  count,
  close,
  link,
  under,
  nameInLine,
  children,
}: {
  under?: (rename: () => void, name?: string) => React.ReactNode; // on a phone, a one-wolt chat's session line and its buttons: cells of this head, so there is one bar
  nameInLine?: boolean; // the line under draws the chat's name itself, so that the name and the line are one thing to tap
  link?: TermLink;
  back?: boolean;
  side?: { on: boolean; flip: () => void; label?: string };
  name?: string;
  onRename?: (name: string) => void;
  color: string;
  count: number;
  close: () => void;
  children: React.ReactNode;
}) {
  const [editing, setEditing] = useState(false); // renaming the chat: its title becomes a box
  return (
    <div role="region" aria-label="Chat" className="column h-full flex flex-col overflow-hidden bg-paper">
      {/* one slim line, like Slack: the chat's colour dot and name, the side pane switch */}
      <div
        className={
          under
            ? "group relative flex-none pt-[env(safe-area-inset-top)] pb-1 grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-1 pl-1 pr-2 border-b border-line bg-paper"
            : `group relative flex-none min-h-12 pt-[env(safe-area-inset-top)] flex items-center gap-2 ${back ? "pl-1" : "pl-5"} pr-2 border-b border-line bg-paper`
        }
      >
        {back && (
          <button
            type="button"
            aria-label="Back to the chats"
            onClick={close}
            className={`flex-none w-9 h-10 grid place-items-center border-0 bg-transparent text-acc cursor-pointer ${under ? "row-span-2" : ""}`}
          >
            <ChevronLeft size={24} />
          </button>
        )}
        {/* in the lodge the dot says how the page's line to the lodge stands; elsewhere it is the chat's own colour */}
        {under ? null : link ? (
          <i
            role="status"
            aria-label={link.text}
            title={link.text}
            className={`flex-none w-2.5 h-2.5 rounded-full transition-colors duration-200 ${link.state === "connected" ? "bg-working" : link.state === "connecting" ? "bg-waiting animate-pulse motion-reduce:animate-none" : "bg-acc"}`}
          />
        ) : (
          <i className="flex-none w-2.5 h-2.5 rounded-full" style={{ background: color }} />
        )}
        <div
          hidden={!!under && !!nameInLine && !editing}
          className={`min-w-0 flex-1 flex items-center gap-1.5 ${under ? "col-start-2 row-start-1" : ""}`}
        >
          {editing ? (
            <input
              autoFocus
              defaultValue={name}
              maxLength={80}
              aria-label="Chat name"
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
                if (e.key === "Escape") {
                  e.currentTarget.value = name || "";
                  e.currentTarget.blur();
                }
              }}
              onBlur={(e) => {
                setEditing(false);
                const v = e.currentTarget.value.trim();
                if (v !== (name || "")) onRename?.(v);
              }}
              className="w-full max-w-[520px] -ml-1.5 font-semibold text-reading text-ink rounded-md border border-acc bg-surface px-1.5 py-0.5 outline-none"
            />
          ) : (
            <>
              {under ? <span className="min-w-0 truncate font-semibold text-reading text-ink">{name}</span> : null}
              <button
                type="button"
                hidden={!!under}
                disabled={!onRename}
                title={onRename ? "Click to rename" : undefined}
                onClick={() => setEditing(true)}
                className="min-w-0 truncate -ml-1.5 px-1.5 py-0.5 rounded-md border border-transparent bg-transparent text-left font-semibold text-reading text-ink cursor-text enabled:hover:bg-surface enabled:hover:border-line disabled:cursor-default transition-colors"
              >
                {name}
              </button>
              <span className="flex-none text-small text-dim max-sm:hidden">
                · {count + 1} {count ? "messages" : "message"}
              </span>
            </>
          )}
        </div>
        {under?.(() => setEditing(true), nameInLine && !editing ? name || "" : undefined)}
        {!under && link && link.state !== "connected" && <LinkPill link={link} bare />}{" "}
        {/* trouble also says its word, not colour alone */}
        {side && !under && (
          <button
            type="button"
            aria-label={side.label || (side.on ? "Hide the side pane" : "Show the side pane")}
            title={side.label || "Who's in it, pages, files"}
            onClick={side.flip}
            className={`relative flex-none w-8 h-8 grid place-items-center border-0 bg-transparent cursor-pointer rounded-md hover:bg-wash ${side.on ? "text-ink" : "text-dim"}`}
          >
            <PanelRight size={17} />
          </button>
        )}
      </div>
      {children}
    </div>
  );
}

function useSwipeBack(close: () => void) {
  const el = useRef<HTMLDivElement>(null),
    s = useRef<Pt | null>(null),
    v = useRef(0);
  const lifts = (on: boolean) => el.current?.toggleAttribute("data-swiping", on); // the list under it shows: index.css
  const back = () => {
    lifts(true);
    glide(el.current, "translateX(100%)");
    setTimeout(close, 200);
  };
  return {
    el,
    back,
    handlers: {
      // from anywhere on the left half (not only the very edge, which the phone's browser keeps for its own back swipe),
      // but not from a box you type in or something that scrolls sideways itself (code, a row of pictures)
      onTouchStart: (e: React.TouchEvent) => {
        const t = e.touches[0],
          from = e.target as HTMLElement;
        const own = from.closest?.("textarea, input, pre, .shp-code, [data-swipe-own]");
        s.current =
          !own && t.clientX < window.innerWidth * 0.5
            ? { x: t.clientX, y: t.clientY, t: performance.now(), dx: 0 }
            : null;
        v.current = 0;
      },
      onTouchMove: (e: React.TouchEvent) => {
        const p = s.current;
        if (!p) return;
        v.current = track(p, e);
        if (p.dir === "y") {
          s.current = null;
          return;
        } // that's a scroll
        const d = el.current;
        if (!d || p.dir !== "x") return;
        lifts(true);
        d.style.transition = "none";
        d.style.transform = `translateX(${Math.max(0, p.dx)}px)`;
        d.style.boxShadow = "-8px 0 24px #18100a22";
      },
      onTouchEnd: () => {
        const p = s.current;
        s.current = null;
        if (!p || p.dir !== "x") return;
        if (p.dx > 70 || (p.dx > 25 && v.current > 0.3)) back();
        else {
          glide(el.current, "translateX(0)");
          setTimeout(() => s.current?.dir !== "x" && lifts(false), 250);
        }
      },
      // the phone took the touch away (a call, its own gesture): the chat goes back and covers the list again
      onTouchCancel: () => {
        const p = s.current;
        s.current = null;
        if (p?.dir !== "x") return;
        glide(el.current, "translateX(0)");
        setTimeout(() => s.current?.dir !== "x" && lifts(false), 250);
      },
    },
  };
}

// The menu, like Slack's: drag it out from the left edge of the main screen, push it back to the left to close.
function useMenuSwipe(menu: boolean, setMenu: (open: boolean) => void, canOpen: boolean) {
  const panel = useRef<HTMLElement>(null),
    scrim = useRef<HTMLDivElement>(null),
    s = useRef<(Pt & { open: boolean }) | null>(null),
    v = useRef(0);
  const width = () => panel.current?.offsetWidth || 300;
  const place = (dx: number) => {
    // dx: how far the panel is out, 0 (shut) to its width (open)
    const p = panel.current,
      c = scrim.current;
    if (!p || !c) return;
    p.style.transition = "none";
    p.style.transform = `translateX(${dx - width()}px)`;
    c.style.transition = "none";
    c.style.opacity = String(dx / width());
    c.style.pointerEvents = "none";
  };
  const release = () => {
    for (const e of [panel.current, scrim.current])
      if (e) {
        e.style.transition = "";
        e.style.transform = "";
        e.style.opacity = "";
        e.style.pointerEvents = "";
      }
  };
  const begin = (e: React.TouchEvent, open: boolean) => {
    const t = e.touches[0];
    s.current = { x: t.clientX, y: t.clientY, t: performance.now(), dx: 0, open };
    v.current = 0;
  };
  const move = (e: React.TouchEvent) => {
    const p = s.current;
    if (!p) return;
    v.current = track(p, e);
    if (p.dir === "y") {
      s.current = null;
      release();
      return;
    }
    if (p.dir === "x") place(Math.min(width(), Math.max(0, (p.open ? 0 : width()) + p.dx)));
  };
  const end = () => {
    const p = s.current;
    s.current = null;
    if (!p || p.dir !== "x") return;
    const open = p.open
      ? p.dx > 70 || (p.dx > 20 && v.current > 0.4)
      : !(p.dx < -70 || (p.dx < -20 && v.current < -0.4));
    // glide from where your finger left it, then hand back to the classes, which by then agree
    const p2 = panel.current,
      c = scrim.current;
    if (p2) {
      p2.style.transition = "transform .22s cubic-bezier(.2,.8,.2,1)";
      p2.style.transform = open ? "translateX(0)" : "translateX(-100%)";
    }
    if (c) {
      c.style.transition = "opacity .22s";
      c.style.opacity = open ? "1" : "0";
    }
    setMenu(open);
    setTimeout(release, 260);
  };
  return {
    panel,
    scrim,
    screen: {
      onTouchStart: (e: React.TouchEvent) => {
        if (!menu && canOpen && e.touches[0].clientX < 28) begin(e, true);
      },
      onTouchMove: move,
      onTouchEnd: end,
    },
    // the menu sits inside the screen, so its touches stop here instead of being counted twice
    menu: {
      onTouchStart: (e: React.TouchEvent) => {
        e.stopPropagation();
        if (menu) begin(e, false);
      },
      onTouchMove: (e: React.TouchEvent) => {
        e.stopPropagation();
        move(e);
      },
      onTouchEnd: (e: React.TouchEvent) => {
        e.stopPropagation();
        end();
      },
    },
  };
}

// Through the relay the room lives on its host's computer. When that computer sleeps or the room is closed, say so
// plainly (the pipe keeps trying by itself); a link without its key can't work at all.
function Offline({ missing, state }: { missing: boolean; state: PipeState }) {
  const [title, text] = missing
    ? ["This link is missing its key", "Open the full link you were sent, including everything after the #."]
    : state === "refused"
      ? ["This link doesn't open this room", "Its key is wrong or old. Ask whoever sent it for a fresh link."]
      : state === "connecting"
        ? ["Connecting to the room…", "It runs on its host's computer, sealed through shellphone.woltspace.app."]
        : [
            "This room is offline",
            "Its host's computer is asleep, or the room was closed. It comes back here by itself when the room is up again.",
          ];
  return (
    <div className="absolute inset-0 z-menu bg-paper/95 grid place-items-center px-8 text-center">
      <div>
        <div className="font-mono font-semibold text-acc text-lg mb-2">{title}</div>
        <p className="text-sm text-dim leading-snug mb-4">{text}</p>
        {state === "offline" && !missing && (
          <button
            type="button"
            onClick={() => location.reload()}
            className="font-mono text-sm px-4 py-2 rounded-lg border border-acc text-acc bg-transparent cursor-pointer"
          >
            Try again now
          </button>
        )}
      </div>
    </div>
  );
}

// Until the room's first answer: say so, instead of an empty chat. A failed fetch keeps retrying by itself and says so, with a button.
// (index.html shows the same words before the script has even loaded.)
const WAVES = `<style>.w1{animation:sp-in 0.8s steps(1) infinite}.w2{animation:sp-out 0.8s steps(1) infinite}@media (prefers-reduced-motion:reduce){.w1,.w2{animation:none}}@keyframes sp-in{0%{opacity:.15}20%{opacity:1}85%{opacity:.15}}@keyframes sp-out{0%{opacity:.15}45%{opacity:1}85%{opacity:.15}}</style><g class="w1" fill="currentColor"><rect x="87" y="106" width="16" height="8"/><rect x="79" y="114" width="8" height="8"/><rect x="103" y="114" width="8" height="8"/></g><g class="w2" fill="currentColor"><rect x="79" y="82" width="32" height="8"/><rect x="71" y="90" width="8" height="8"/><rect x="111" y="90" width="8" height="8"/><rect x="63" y="98" width="8" height="8"/><rect x="119" y="98" width="8" height="8"/></g>`; // the icon's signal arcs, pulsing (same as index.html)
function Opening({ problem }: { problem: string }) {
  return (
    <div className="absolute inset-0 z-sheet bg-paper grid place-items-center px-8 text-center">
      <div>
        <div className="relative w-[120px] h-[120px] mx-auto mb-3">
          <img src={opening} alt="" className="w-full h-full [image-rendering:pixelated]" />
          <svg
            viewBox="0 0 512 512"
            className="absolute inset-0 w-full h-full text-acc"
            dangerouslySetInnerHTML={{ __html: WAVES }}
          />
        </div>
        <div className="font-mono font-semibold text-acc text-lg mb-2">
          {problem ? "Can't reach the room" : "loading shellphone…"}
        </div>
        {problem && (
          <>
            <p className="text-sm text-dim leading-snug mb-4">{problem}</p>
            <button
              type="button"
              onClick={() => location.reload()}
              className="font-mono text-sm px-4 py-2 rounded-lg border border-acc text-acc bg-transparent cursor-pointer"
            >
              Try again now
            </button>
          </>
        )}
      </div>
    </div>
  );
}

// Someone who came in with the invite link says who they are, once. The name isn't checked: the room marks them "guest".
function NameFirst({ done }: { done: () => void }) {
  const [name, setName] = useState(""),
    [busy, setBusy] = useState(false),
    [problem, setProblem] = useState("");
  const go = async () => {
    if (!name.trim() || busy) return;
    setBusy(true);
    const problem = await becomeGuest(name.trim());
    setBusy(false);
    if (problem) setProblem(problem);
    else done();
  };
  return (
    <div className="absolute inset-0 z-menu bg-paper grid place-items-center px-8 text-center">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          go();
        }}
        className="w-full max-w-xs"
      >
        <div className="font-mono font-semibold text-acc text-lg mb-2">&gt; you're invited</div>
        <p className="text-sm text-dim leading-snug mb-4">What should the humans and agents here call you?</p>
        <input
          autoFocus
          value={name}
          maxLength={40}
          onChange={(e) => setName(e.target.value)}
          placeholder="your name"
          className="w-full bg-panel border border-line rounded-field px-3 py-2.5 text-base outline-none focus:shadow-[0_0_0_1px_var(--color-acc)] mb-3"
        />
        <button
          type="submit"
          disabled={!name.trim() || busy}
          className="w-full font-mono font-semibold text-sm px-4 py-2.5 rounded-lg border-0 bg-acc text-white cursor-pointer disabled:opacity-40"
        >
          {busy ? "joining…" : "join the room"}
        </button>
        {problem && <p className="text-xs text-acc mt-3">{problem}</p>}
        <p className="text-xs text-dim mt-4">You'll show as a guest: nobody checked this name.</p>
      </form>
    </div>
  );
}

export function App() {
  const dockRef = useRef<{
    open: (s: Shown, from: From) => void;
    watch: (thread: string) => void;
  } | null>(null); // set while the dock is up: what opens in its tabs, sides and faces
  useFit();
  useLook(); // the drawn faces are redone when the page turns light or dark
  const { state: told, msgs, setMsgs, error, setError, person, after, refresh, link: line } = useRoom();
  const state = useMemo(() => withNewChats(told, msgs), [told, msgs]);
  // the page's own line to the lodge, said the way a terminal says its connection: the pill in a chat's bar shows it
  const lodgeLink: TermLink =
    line === "live"
      ? { state: "connected", text: "connected" }
      : line === "retry"
        ? { state: "connecting", text: "reconnecting" }
        : { state: "disconnected", text: "offline" };
  wear(
    state.looks,
    state.faces,
    state.members.wolts.map((w) => w.wolt),
  ); // every face drawn below wears its hat
  roomWolts.splice(0, roomWolts.length, ...state.members.wolts); // and each wolt's face is in its own colour
  const sessionTitles = Object.fromEntries(
    Object.entries(state.session_info || {}).flatMap(([id, info]) =>
      info?.title && cleanPreview(info.title) ? [[id, cleanPreview(info.title)]] : [],
    ),
  );
  const namesKey = JSON.stringify([state.names || {}, sessionTitles]);
  // only when the names change, so a rename shows before the room confirms it
  useMemo(() => {
    const [names, sessions] = JSON.parse(namesKey);
    nameChats(names, sessions);
  }, [namesKey]);
  const firstState = useRef(told),
    loading = told === firstState.current && !told.cached; // nothing from the room yet
  const [naming, setNaming] = useState(needsName); // an invite link: who are you, first
  const [link, setLink] = useState<PipeState>("open"); // through the relay: is the room's computer there?
  useEffect(() => (relayRoom ? onRelayState(setLink) : undefined), []);
  const [listening, setListening] = useState<AudioContext | null | false>(false);
  const [micBlocked, setMicBlocked] = useState(false); // the phone said no to the mic: offer to ask again, or reload
  const [viewing, setViewing] = useState<{ urls: string[]; names?: string[]; at: number } | null>(null);
  // The tray: on, a sheet over the chat (a lodge phone on a small screen), showing at ("site" or "p:" + a page id).
  // Off, at "p:" + an id is a page open full screen.
  const [tray, setTray] = useState<{ on: boolean; at: string }>({ on: false, at: "" });
  const paging = tray.at.startsWith("p:") ? tray.at.slice(2) : "",
    siteOn = tray.at === "site",
    sheetOn = tray.on;
  const setPaging = (id: string) => setTray((t) => ({ ...t, at: id ? "p:" + id : "" }));
  // a lodge phone on a wide screen gets the dock (Dock.tsx)
  const wide = typeof window !== "undefined" && window.matchMedia(`(min-width: ${DOCK_MIN}px)`).matches;
  const pageTab =
    typeof location !== "undefined" ? decodeURIComponent((location.hash.match(/^#page=([\w-]+)/) || [])[1] || "") : "";
  // a computer screen: the chats on the left, the open chat beside them (the phone keeps its one screen at a time)
  const [roomy, setRoomy] = useState(
    () => typeof window !== "undefined" && window.matchMedia(`(min-width: ${MEDIUM_MIN}px)`).matches,
  );
  const [broad, setBroad] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(min-width: 1200px)").matches,
  ); // room for a third pane
  useEffect(() => {
    const m = window.matchMedia("(min-width: 1200px)"),
      on = () => setBroad(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  useEffect(() => {
    const m = window.matchMedia(`(min-width: ${MEDIUM_MIN}px)`),
      on = () => setRoomy(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  // the open chat is in the address (#c=ID), so a reload, or a copied link, brings you back to it
  const [thread, setThread] = useState(() =>
    typeof location !== "undefined" ? (location.hash.match(/^#c=([\w-]+)/) || [])[1] || "" : "",
  );
  const [adding, setAdding] = useState(false); // the "add an agent" sheet  // the message whose thread is open
  const retryRef = useRef((_cid: string) => {});
  const stickMain = useRef((_on?: boolean) => {}),
    stickThread = useRef((_on?: boolean) => {});
  // reactions: the room's, with yours shown the moment you tap (until the room's copy says the same)
  const [myReacts, setMyReacts] = useState<Record<string, string>>({});
  const reactions = (id: string) => {
    const room = state.reactions?.[id] || [],
      me = "p:" + state.me;
    if (!(id in myReacts)) return room;
    const rest = room.filter((r) => r.who !== me);
    return myReacts[id] ? [...rest, { who: me, emoji: myReacts[id] }] : rest;
  };
  useEffect(() => {
    // the room caught up: its copy takes over
    setMyReacts((o) => {
      const n = { ...o };
      let changed = false;
      for (const [id, e] of Object.entries(o))
        if (((state.reactions?.[id] || []).find((r) => r.who === "p:" + state.me)?.emoji || "") === e) {
          delete n[id];
          changed = true;
        }
      return changed ? n : o;
    });
  }, [state.reactions]);
  const react = (id: string, emoji: string) => {
    setMyReacts((o) => ({ ...o, [id]: emoji }));
    send("/api/react", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, emoji }),
    }).then((r) => {
      if (!r || !r.ok) {
        setMyReacts((o) => {
          const n = { ...o };
          delete n[id];
          return n;
        });
        setError("Couldn't react: try again");
      }
    });
  };
  const ctx: Ctx = {
    openWho: (w: string) => setWho(w),
    sayIn: (t: string, text: string) => sayIn(t, text),
    openSession: (w: string, name: string) => void openSession(w, name),
    openSessions: () => {
      if (!thread) return;
      const { w } = chatNow();
      if (w) setWho("w:" + w);
    },
    me: state.me,
    person,
    wolts: state.members.wolts,
    people: state.members.people,
    seen: state.seen || {},
    all: msgs,
    view: (urls, at = 0, names) => setViewing({ urls, names, at }),
    retry: (cid) => retryRef.current(cid),
    openPage: (id: string) => openHere({ kind: "page", id }, "chat"),
    terminals: state.terminals,
    pages: roomPages,
    freshChat: (place) => !!place && !state.groups?.[place],
    openTerminal: (place, wolt) => {
      if (!place || state.groups?.[place]) return undefined;
      const root = msgs.find((m) => m.id === place);
      if (!root) return undefined;
      const chat = chatsByWolt([root], replies, state, seen)[0];
      if (!chat || chat.group || chat.wolt !== wolt || !chatTerm(place, wolt).link) return undefined;
      return () => openTerminal(place, wolt, "chat");
    },
    peek: (place, wolt, dive) => {
      if (!chatTerm(place, wolt).frame) return undefined;
      return (row) => {
        // the size "dive in" would draw the terminal at: a dock chat's own pane, else the whole page under its top bar
        const size = (dockRef.current && paneSize(row)) || {
          w: window.innerWidth,
          h: (window.visualViewport?.height ?? window.innerHeight) - TERM_HEAD,
        };
        setPeeking({ place, wolt, dive, size });
      };
    },
    // who's working where ("" the main chat, else a thread); a room that doesn't say where: everywhere, as before
    busy: (place: string) =>
      state.members.wolts.filter((w) =>
        state.working_in ? (state.working_in[w.wolt] || []).includes(place) : !!state.working?.[w.wolt],
      ),
    reactions,
    myReaction: (id: string) => reactions(id).find((r) => r.who === "p:" + state.me)?.emoji,
    react,
  };

  // Threads the Matrix way: a reply carries the id of the message its thread hangs off. The main chat shows only the rest.
  const { main, replies } = useMemo(() => {
    const replies = new Map<string, Msg[]>(),
      main: Msg[] = [];
    // a change to a page posted in the main chat goes under that page's message: it's a chat of its own now
    const pageAt = new Map<string, string>();
    for (const m of msgs) if (m.page && !m.thread) pageAt.set(m.page.id, m.id);
    for (const m of msgs) {
      const under = m.thread || (m.kind === "activity" && m.activity ? pageAt.get(m.activity.page) : undefined);
      if (under) replies.set(under, [...(replies.get(under) || []), m]);
      else main.push(m);
    }
    return { main, replies };
  }, [msgs]);
  const root = thread ? msgs.find((m) => m.id === thread) : undefined;
  const [menu, setMenu] = useState(false);
  const [who, setWho] = useState<Who>(""); // someone's card, opened from the strip
  const [mapChat, setMapChat] = useState(false); // the open chat sits over the lodge map (a wolt tapped there), not in place of it
  const [unifiedWolt, setUnifiedWolt] = useState<{ wolt: string; focus: string | null; target: string } | null>(null);
  const open = (id: string) => {
    setUnifiedWolt(null);
    setThread(id);
  }; // opened from the threads list, back returns to it
  const openWoltChat = (wolt: string, focusChatId?: string) => {
    setThread("");
    setUnifiedWolt({ wolt, focus: focusChatId || null, target: focusChatId || "" });
  };
  const hasOpenChat = Boolean(thread || unifiedWolt);
  // A lodge phone with a keyboard: hop between chats without the mouse, the way you hop between panes in a terminal.
  // Alt+↓/↑ the next and the previous chat (the list's own order), Alt+1…9 straight to one, Alt+` back to the chat you
  // were just in, ⌘K or Ctrl+K to the search box. After a hop the cursor is in the message box.
  // a lodge phone on a wide screen has two places on its rail: Home (the lodge, and what waits on you) and Messages (the chats)
  const [spot, setSpot] = useState<Spot>(() => {
    try {
      const v = localStorage.getItem("lodge-place");
      return v === "messages" || v === "wolts" ? v : "home";
    } catch {
      return "home";
    }
  });
  const place = (to: Spot) => {
    setSpot(to);
    try {
      localStorage.setItem("lodge-place", to);
    } catch {
      /* fine */
    }
  };
  useEffect(() => {
    if (thread || unifiedWolt) place("messages");
  }, [thread, unifiedWolt]); // a chat opened from anywhere is in Messages
  // the chats on your desk, as tabs: a chat you open joins them and stays until you close its tab (remembered on this computer)
  const [tabs, setTabs] = useState<string[]>(() => {
    try {
      const v = JSON.parse(localStorage.getItem("lodge-tabs") || "[]");
      return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, 12) : [];
    } catch {
      return [];
    }
  });
  useEffect(() => {
    if (thread) setTabs((t) => (t.includes(thread) ? t : [...t, thread].slice(-12)));
  }, [thread]);
  useEffect(() => {
    try {
      localStorage.setItem("lodge-tabs", JSON.stringify(tabs));
    } catch {
      /* fine */
    }
  }, [tabs]);
  // the list of chats is a pane you can collapse while a chat is open: its own button, Messages on the rail, or ⌘K brings it back
  const [listShut, setListShut] = useState(() => {
    try {
      return localStorage.getItem("lodge-list-shut") === "1";
    } catch {
      return false;
    }
  });
  const shutList = (to: boolean) => {
    setListShut(to);
    try {
      localStorage.setItem("lodge-list-shut", to ? "1" : "0");
    } catch {
      /* fine */
    }
  };
  const closeTab = (id: string) => {
    const at = tabs.indexOf(id),
      rest = tabs.filter((x) => x !== id);
    setTabs(rest);
    if (id === thread) setThread(rest[Math.min(at, rest.length - 1)] || "");
  };
  const keys = useRef<{ ids: string[]; tabs: string[]; thread: string; last: string; on: boolean; list: () => void }>({
    ids: [],
    tabs: [],
    thread: "",
    last: "",
    on: false,
    list: () => {},
  });
  useEffect(() => {
    const k = keys.current;
    if (k.thread !== thread) {
      if (k.thread) k.last = k.thread;
      k.thread = thread;
    }
  }, [thread]);
  useEffect(() => {
    const go = (id?: string) => {
      if (!id) return;
      setThread(id);
      window.setTimeout(() => document.querySelector<HTMLTextAreaElement>("[data-composer] textarea")?.focus(), 60);
    };
    const down = (e: KeyboardEvent) => {
      const k = keys.current;
      if (!k.on || e.defaultPrevented) return;
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        k.list(); // the list may be folded away: bring it back, then put the cursor in its search
        window.setTimeout(() => {
          const box = document.querySelector<HTMLInputElement>("[data-chat-search]");
          if (box) {
            box.focus();
            box.select();
          }
        }, 60);
        return;
      }
      if (!e.altKey || e.metaKey || e.ctrlKey) return;
      const at = k.ids.indexOf(k.thread),
        digit = /^Digit([1-9])$/.exec(e.code);
      const tab = k.tabs.indexOf(k.thread),
        side = e.code === "ArrowRight" ? 1 : e.code === "ArrowLeft" ? -1 : 0;
      if (
        side &&
        k.tabs.length &&
        !(
          e.target instanceof HTMLElement &&
          e.target.closest("input,textarea,[contenteditable]") &&
          (e.target as HTMLInputElement).value
        )
      ) {
        // with words in the box, Alt+←/→ still moves by word
        e.preventDefault();
        const next = k.tabs[tab < 0 ? 0 : (tab + side + k.tabs.length) % k.tabs.length];
        if (next && next !== k.thread) go(next);
        return;
      }
      const to =
        e.code === "ArrowDown"
          ? k.ids[at < 0 ? 0 : Math.min(at + 1, k.ids.length - 1)]
          : e.code === "ArrowUp"
            ? k.ids[at < 0 ? 0 : Math.max(at - 1, 0)]
            : e.code === "Backquote"
              ? k.ids.includes(k.last)
                ? k.last
                : undefined
              : digit
                ? k.ids[Number(digit[1]) - 1]
                : undefined;
      if (e.code === "ArrowDown" || e.code === "ArrowUp" || e.code === "Backquote" || digit) e.preventDefault(); // or Alt types a symbol into the box
      if (to && to !== k.thread) go(to);
    };
    window.addEventListener("keydown", down);
    return () => window.removeEventListener("keydown", down);
  }, []);
  const { seen, mark } = useSeen(state.read);
  // an open thread counts as read, including replies that arrive while you're in it
  useEffect(() => {
    const r = replies.get(thread),
      first = msgs.find((m) => m.id === thread);
    const last = r?.length ? r.at(-1) : first;
    if (thread && last) mark(thread, last.n);
  }, [thread, replies, msgs]);
  // Home as the chats: no main chat to talk in. Every thread is a chat, and so is every message said in the main chat, by a
  // person or a wolt: it starts one, and the answers go under it.
  const [starting, setStarting] = useState(false);
  const [termOver, setTermOver] = useState<{ url: string; wolt: string; name?: string } | null>(null); // a terminal over the whole page (phone, narrow window)
  const [peeking, setPeeking] = useState<{
    place: string;
    wolt: string;
    dive: () => void;
    size: { w: number; h: number };
  } | null>(null); // a look at one first (PeekWindow)
  const [sessions, setSessions] = useState<{ wolt: string; current: string; terminal?: string } | null>(null); // draft page-quote session picker
  const [newSessionModal, setNewSessionModal] = useState<{
    wolt: string;
    fromThread?: string;
    fromSession?: string;
  } | null>(null);
  const [conflicts, setConflicts] = useState<Record<string, ConflictDraft>>({});
  const [appsOpen, setAppsOpen] = useState(false); // a lodge phone: the ⚡ tray's apps (an app opens in its own tab)
  const [wolves, setWolves] = useState<{ wolt?: string } | null>(null); // a lodge phone: the wolves sheet, optionally one wolt's own
  const [lodgeSettings, setLodgeSettings] = useState(false); // a lodge phone: the lodge's own settings sheet
  const roots = main.filter((m) => replies.has(m.id) || m.kind === "human" || m.kind === "wolt");
  const [only, setOnly] = useState(""); // a lodge phone: the new chat is a DM with this wolt
  const toWolt = (w: string) => {
    const dm = pickPreferredWoltChat(w, chatsByWolt(roots, replies, state, seen), state);
    if (dm) return open(dm.id);
    // a session of it already runs (another wolt made it, a terminal): the lodge keeps it a chat joined to that session
    joinRunning(w).then(({ thread }) => {
      if (thread) refresh().then(() => open(thread));
      else draftChat(w);
    });
  };
  // A session just started (the welcome card's "Say hi", a wolt just made): you watch it wake, as the classic lodge
  // showed it. The lodge keeps a chat joined to that session (its notice opens it), opened here on its terminal face
  // (its site beside it on the desk); the chat face is one tap away and talks to the same session. Nothing is typed
  // for you. A lodge that kept no chat: a placeholder on this page, as before.
  const watch = useRef((_w: string, _s: string, _t = "") => {});
  watch.current = (w, s, kept) => {
    if (!s || !state.terminal_here) return toWolt(w);
    const show = (t: string) => {
      if (kept) open(t);
      if (dockRef.current) dockRef.current.watch(t);
      else setTermOver({ url: `/tui?session=${encodeURIComponent(s)}&view=terminal`, wolt: w }); // phone, medium: over the chat
    };
    if (kept)
      refresh().then(() => show(kept)); // the room has the chat before it opens, so its tab is never "gone"
    else show(draftChat(w, true, false, { session: s }));
  };
  const hello = (w: string) =>
    sayHello(w).then(({ session, thread }) =>
      session
        ? watch.current(w, session, thread)
        : setError(`Couldn't wake ${woltName(w, state.members.wolts)}. Try again.`),
    );
  useEffect(() => {
    const on = (e: Event) => {
      const d = (e as CustomEvent<{ wolt: string; session: string; thread?: string }>).detail;
      if (d?.wolt) watch.current(d.wolt, d.session, d.thread || "");
    };
    window.addEventListener("lodge:watch", on);
    return () => window.removeEventListener("lodge:watch", on);
  }, []);
  // a new lodge (no chat yet, its starter wolt waiting) opens on Home, where the welcome card is, not on an empty list
  const welcomed = useRef(false);
  useEffect(() => {
    if (loading || welcomed.current) return;
    welcomed.current = true;
    if (!chatsByWolt(roots, replies, state, seen).length && starterWolt(state)) {
      setMob("home");
      place("home");
    }
  }, [loading, roots, replies, state, seen, place]); // looked at once, when the room first answers
  // a wolt tapped on the lodge map: its chat slides up over the map, which stays; a wolt you have no chat with yet opens its card
  // a wolt tapped on the lodge map: its chat where opener.ts says (a popup over the map on a phone), else its card
  const chatOnMap = (w: string) => {
    const dm = pickPreferredWoltChat(w, chatsByWolt(roots, replies, state, seen), state);
    if (!dm) return setWho("w:" + w);
    setMapChat(
      placeOf({ kind: "chat", thread: dm.id }, { layout: roomy ? "medium" : "phone", from: "map" }).at === "popup",
    );
    setThread(dm.id);
  };
  useEffect(() => {
    if (!thread) setMapChat(false);
  }, [thread]);
  const card = (w: string) => setWho("w:" + w); // a lodge phone: a tap on a wolt anywhere opens its card (Profile.tsx), and the card leads on
  // a lodge phone on a phone: the ☰ menu goes to the same places as the rail on a wide screen (chats, home, wolts, map, apps)
  const [mob, setMob] = useState<"chats" | "home" | "wolts">("chats");
  const backBar = (t: string) => (
    <div className="sticky top-0 z-[2] flex items-center gap-1 px-2 pb-1.5 pt-[calc(6px+env(safe-area-inset-top))] bg-paper border-b border-line">
      <button
        type="button"
        onClick={() => setMob("chats")}
        className="flex items-center gap-0.5 h-9 px-2 rounded-lg border-0 bg-transparent font-mono text-ui text-acc cursor-pointer active:bg-panel"
      >
        <ChevronLeft size={18} />
        Messages
      </button>
      <b className="ml-auto mr-2 font-mono text-ui text-dim">{t}</b>
    </div>
  );
  const mobPage =
    mob === "home" ? (
      <div key="home">
        {backBar("Home")}
        <LodgeHome
          narrow
          state={state}
          chats={chatsByWolt(roots, replies, state, seen)}
          onOpen={open}
          onWolt={card}
          onHello={hello}
        />
      </div>
    ) : mob === "wolts" ? (
      <div key="wolts">
        {backBar("Wolts")}
        <WoltsPage
          state={state}
          ctx={ctx}
          chats={chatsByWolt(roots, replies, state, seen)}
          onWolt={card}
          onMade={toWolt}
          strip={null}
        />
      </div>
    ) : null;
  const covered = !roomy && (hasOpenChat ? !mapChat : !!mobPage); // on a phone: the chat list is behind an open chat, or Home or Wolts
  const homeView = state.layout ? (
    <div className="pb-24">
      <WoltStrip left only={state.active} state={state} person={person} open onPick={setWho} />
      <SessionsList
        embedded
        state={state}
        ctx={ctx}
        chats={chatsByWolt(roots, replies, state, seen)}
        current={thread}
        currentWolt={unifiedWolt?.wolt}
        onOpenChat={open}
        onOpenWoltChat={openWoltChat}
        onOpenSession={(wolt, name) => {
          setMob("chats");
          void openSession(wolt, name);
        }}
        onStartWolt={toWolt}
        onHello={hello}
      />
    </div>
  ) : null;
  const settledSlot = useRef(new Map<string, string>());
  const chatKey = (thread && (settledSlot.current.get(thread) || root?.cid)) || thread;
  // a chat you just started opens under the name your phone gave it, then follows it to the room's own id
  useEffect(() => {
    if (!thread || msgs.some((m) => m.id === thread)) return;
    const real = msgs.find((m) => m.cid === thread);
    if (real) {
      // sent from a draft into a chat that already existed, the room's copy is a reply there: the chat is its parent
      const home = real.thread || real.id;
      if (thread !== home) {
        settledSlot.current.set(home, settledSlot.current.get(thread) || thread);
        moveDraft(thread, home);
      }
      setThread(home);
    }
  }, [msgs, thread]);
  const freshCount = roots.filter(
    (r) => unread(replies.get(r.id) || [], seen[r.id], state.me) || rootFresh(r, seen, state.me),
  ).length;
  // on a phone: from the left edge, a chat slides back to the chat list, and the side pane back to its chat
  const swipe = useSwipeBack(() => {
    setThread("");
    setUnifiedWolt(null);
  });

  // Where the app opens. A tapped notification lands on its message: inside its thread if it's a reply, or the main
  // chat scrolled to it. Opening it normally, or coming back after a while, lands home: the threads list.
  const target = useRef<{ m: string; t: string } | null>(null);
  const [landing, setLanding] = useState(0);
  const went = useRef({ m: "", at: 0 }); // the last message landed on, so the same tap arriving two ways lands once
  const goTo = (url: string) => {
    const h = new URLSearchParams(new URL(url, location.href).hash.slice(1));
    if (!h.get("m") || (h.get("m") === went.current.m && Date.now() - went.current.at < 10_000)) return;
    went.current = { m: h.get("m")!, at: Date.now() };
    target.current = { m: h.get("m")!, t: h.get("t") || "" };
    // the address says where we're going until we get there, so a reload on the way (a room update) still lands
    history.replaceState(
      null,
      "",
      location.pathname +
        "#m=" +
        encodeURIComponent(h.get("m")!) +
        (h.get("t") ? "&t=" + encodeURIComponent(h.get("t")!) : ""),
    );
    setMenu(false);
    if (target.current.t) open(target.current.t);
    else setThread(""); // no jump to the bottom: we're going to the message
    setLanding((x) => x + 1);
    const mine = target.current;
    setTimeout(() => {
      if (target.current === mine) {
        target.current = null;
        history.replaceState(null, "", location.pathname);
      }
    }, 8000); // not here after all: let it go
  };
  // the note a tapped notification leaves behind (see sw.js), read once and only if it's fresh
  const noted = async () => {
    try {
      const c = await caches.open("landing"),
        key = new URL("landing-note", location.href).href,
        r = await c.match(key);
      if (!r) return;
      await c.delete(key);
      const n = await r.json();
      if (Date.now() - n.at < 60_000) goTo(n.url); // a tap already handled the other way is skipped there
    } catch {
      /* no caches here: the address and the message still work */
    }
  };
  useEffect(() => {
    goTo(location.href);
    noted();
    const fromNote = (e: MessageEvent) => {
      if (e.data?.type === "open") {
        goTo(e.data.url);
        noted();
      }
    };
    navigator.serviceWorker?.addEventListener("message", fromNote);
    let hidden = 0;
    const seen = () => {
      if (document.hidden) {
        hidden = Date.now();
        return;
      }
      noted();
      if (hidden && Date.now() - hidden > 10 * 60_000 && !target.current) {
        setThread("");
        setMenu(false);
        stickMain.current();
      }
    };
    document.addEventListener("visibilitychange", seen);
    return () => {
      navigator.serviceWorker?.removeEventListener("message", fromNote);
      document.removeEventListener("visibilitychange", seen);
    };
  }, []);
  // once that message is on screen, bring it into view and light it up for a moment
  useEffect(() => {
    const t = target.current;
    if (!t) return;
    const el = [...document.querySelectorAll<HTMLElement>(`[data-mid="${CSS.escape(t.m)}"]`)].at(-1);
    if (!el) return;
    target.current = null; // the address keeps the spot until you leave it, so a reload for an update brings you back here
    // after the feeds have done their own scrolling for this render, so "stay at the bottom" doesn't undo it
    (t.t ? stickThread : stickMain).current(false); // reading back here: stop following the newest
    // and again as the page settles (voice players, cards and pictures above it take their height after a cold start),
    // until you touch or scroll yourself
    let yours = false;
    const mine = () => {
      yours = true;
    };
    for (const ev of ["touchstart", "wheel", "keydown"])
      window.addEventListener(ev, mine, { once: true, capture: true });
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        el.scrollIntoView({ block: "center" });
        el.classList.add("landed");
        setTimeout(() => el.classList.remove("landed"), 3000);
        for (const ms of [250, 700, 1500])
          setTimeout(() => {
            if (!yours && el.isConnected) el.scrollIntoView({ block: "center" });
          }, ms);
      }),
    );
  }, [msgs, thread, landing]);
  useEffect(() => {
    if (pageTab || (/^#(m|page)=/.test(location.hash) && !/^#c=/.test(location.hash))) return; // a landing link or a page tab keeps its own address
    const want = thread ? `#c=${thread}` : "",
      base = location.pathname + location.search;
    const inChat = (history.state as { shpChat?: number } | null)?.shpChat;
    // opening a chat is a step in the browser's history, so the phone's own back swipe (or back button) comes back to
    // the list instead of leaving the shell; a chat open since loading gets the list put under it first
    if (iosApp) {
      if (location.hash !== want) history.replaceState(null, "", base + want);
      return;
    } // see iosApp: no steps to swipe back through
    if (thread && !inChat) {
      history.replaceState(history.state?.lodgeMap ? history.state : null, "", base);
      history.pushState({ shpChat: 1 }, "", base + want);
    } // a chat opened over the lodge map: back lands on the map again
    else if (!thread && inChat) history.back();
    else if (location.hash !== want) history.replaceState(history.state, "", base + want);
  }, [thread]);
  useEffect(() => {
    const back = () => {
      if (!/^#(m|page)=/.test(location.hash)) setThread((location.hash.match(/^#c=([\w-]+)/) || [])[1] || "");
    };
    addEventListener("popstate", back);
    return () => removeEventListener("popstate", back);
  }, []);
  // leaving the spot you landed on (back to the list, another thread) clears it from the address
  useEffect(() => {
    const h = new URLSearchParams(location.hash.slice(1));
    if (h.get("m") && !target.current && (h.get("t") || "") !== thread)
      history.replaceState(null, "", location.pathname);
  }, [thread]);

  // the left edge opens the menu, except over a chat open full screen on a phone, where it goes back instead
  const menuSwipe = useMenuSwipe(menu, setMenu, !(thread && !roomy));

  // Voice notes play when you tap them, never by themselves; playing one stops any other.
  useEffect(() => {
    const mine = (e: Event) => document.querySelectorAll("audio").forEach((a) => a !== e.target && a.pause());
    document.addEventListener("play", mine, true);
    return () => document.removeEventListener("play", mine, true);
  }, []);

  const report = (e: string | null) => setError(e || "");
  const push = usePush(report);
  const stick = () => (thread ? stickThread : stickMain).current();
  const draftEntry = (t?: string) => (t ? msgs.find((m) => m.id === t && m.draft) : undefined);
  // A voice note waits on this phone until the room has it. If it doesn't get there, it stays with "Tap to send again".
  type Typed = {
    cid: string;
    text: string;
    thread?: string;
    title?: string;
    who?: Record<string, "in" | "paused">;
    group?: boolean;
    session?: string;
    origin?: PageOrigin;
    continued_from?: string;
  };
  type Uploaded = ChatTarget & {
    cid: string;
    files: File[];
    local: FileInfo[];
    text: string;
  };
  const targetTo = (tgt?: ChatTarget): string[] | undefined =>
    tgt?.group?.length ? tgt.group : tgt?.wolt ? [tgt.wolt] : undefined;
  const outgoing = useRef(new Map<string, Outgoing | Typed | Uploaded>());
  // a voice note or files a chat refused because its session was over: kept, by that chat, to go into the chat that continues it
  const refused = useRef(new Map<string, Outgoing | Uploaded>());
  const voiceTarget = useRef<ChatTarget | null>(null);
  const [waitShown, setWaitShown] = useState<Record<string, boolean>>({});
  const clearMicPrompt = () => {
    voiceTarget.current = null;
    setMicBlocked(false);
  };
  const closeStarting = () => {
    clearMicPrompt();
    setStarting(false);
    setOnly("");
  };
  const keepMicTarget = useRef(false);
  keepMicTarget.current = starting || listening !== false;
  useEffect(() => {
    if (thread === undefined || keepMicTarget.current) return; // the New message sheet or the recorder is up: its pick stands
    voiceTarget.current = null;
    setMicBlocked(false);
  }, [thread]);
  const waitWhy = (id?: string) => {
    if (!id) return "";
    const r = msgs.find((m) => m.id === id);
    if (!r || r.draft) return "";
    if (r.failed) return "First message didn't send — tap it above to send again.";
    if (r.pending) return "Waiting for the first message to finish sending…";
    return "";
  };
  // A voice note shows as sent the moment you tap send; the room's copy takes its place under the same id once the
  // words are written down. The recording joins it a moment later, when the phone has handed it over.
  const voiceAt = useRef(new Map<string, ChatTarget & { at: number }>());
  function voiceStart(seconds: number) {
    const picked = voiceTarget.current;
    voiceTarget.current = null;
    const d = picked ? undefined : draftEntry(thread);
    const cid = d ? d.id : `v${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
      t = picked || d ? undefined : thread || undefined,
      at = Date.now() / 1000;
    const tgt: ChatTarget = picked
      ? picked
      : d?.draft
        ? { wolt: d.draft, session: d.session, origin: d.origin, continued_from: d.continued_from }
        : { thread: t };
    markSentMotion(cid);
    voiceAt.current.set(cid, { ...tgt, at });
    setListening(false);
    if (picked) {
      setStarting(false);
      setOnly("");
    }
    const to = targetTo(tgt);
    setMsgs((m) => [
      ...m.filter((x) => x.id !== cid),
      {
        id: cid,
        cid,
        n: after.current + 0.9,
        at,
        kind: "human",
        email: state.me,
        text: "",
        audio: "local",
        seconds,
        pending: true,
        thread: t,
        ...(to ? { to } : {}),
        ...(tgt.session ? { session: tgt.session } : {}),
        ...(tgt.origin ? { origin: tgt.origin } : {}),
      },
    ]);
    if (picked) setThread(cid);
    stick();
    return cid;
  }
  async function voice(r: Recording | null, cid?: string) {
    setListening(false);
    const started = cid ? voiceAt.current.get(cid) : undefined;
    if (cid) voiceAt.current.delete(cid);
    if (!r || !cid || !started) {
      if (cid) setMsgs((m) => m.filter((x) => x.id !== cid));
      return;
    } // too short or nothing recorded
    const o: Outgoing = {
      cid,
      owner: state.me,
      blob: r.blob,
      type: r.type,
      seconds: r.seconds,
      ...(r.peaks ? { peaks: r.peaks } : {}),
      thread: started.thread,
      ...(started.wolt ? { wolt: started.wolt } : {}),
      ...(started.group?.length ? { group: started.group } : {}),
      ...(started.session ? { session: started.session } : {}),
      ...(started.origin ? { origin: started.origin } : {}),
      ...(started.continued_from ? { continued_from: started.continued_from } : {}),
      at: started.at,
    };
    shown(cid, { localUrl: URL.createObjectURL(r.blob), seconds: r.seconds, peaks: r.peaks });
    await keep(o);
    sendVoice(o);
  }
  async function sendVoice(o: Outgoing) {
    outgoing.current.set(o.cid, o);
    shown(o.cid, { pending: true, failed: false });
    // A note that doesn't get an answer (the connection dropped, the room was busy) is sent again by itself a few times
    // before it shows "didn't send". The same cid each time, so the room keeps one copy: a try that did get there
    // is handed back, not posted twice. A refusal (4xx) is final.
    let r: Response | null = null;
    const waits = [0, 2000, 5000, 10000];
    for (const [i, wait] of waits.entries()) {
      if (wait) {
        shown(o.cid, { progress: `trying again (${i}/${waits.length - 1})` });
        await new Promise((ok) => setTimeout(ok, wait));
        if (msgsNow.current.some((x) => x.cid === o.cid && x.id !== o.cid)) break;
      }
      shown(o.cid, { progress: "sending" });
      // where it is, as it is: the upload's own progress, then the room writing it down (the speech server isn't asked)
      r = await postChatVoice(
        {
          blob: o.blob,
          type: o.type,
          seconds: o.seconds,
          peaks: o.peaks,
          cid: o.cid,
          thread: o.thread,
          wolt: o.wolt,
          group: o.group,
          session: o.session,
          origin: o.origin,
          continued_from: o.continued_from,
        },
        (part) => shown(o.cid, { progress: part < 1 ? `sending ${Math.round(part * 100)}%` : "transcribing" }),
      );
      if (r?.ok || (r && r.status < 500 && r.status !== 408 && r.status !== 429)) break;
    }
    settle(o.cid, r);
  }
  // Only the copy shown while sending (its id is still the cid) is ever marked; the room's copy never is.
  const shown = (cid: string, f: Partial<Msg>) => setMsgs((m) => m.map((x) => (x.id === cid ? { ...x, ...f } : x)));
  const msgsNow = useRef(msgs);
  msgsNow.current = msgs;
  // The room's answer to a send: its copy takes the place of the one shown while sending (keeping a recording already
  // loaded). If it failed but a poll already brought the room's copy, it did get there: nothing to retry.
  async function settle(cid: string, r: Response | null): Promise<boolean> {
    const real = r?.ok ? ((await r.json().catch(() => null)) as Msg | null) : null;
    const polled = real?.id ? undefined : msgsNow.current.find((x) => x.cid === cid && x.id !== cid);
    const landed = real?.id ? real : polled;
    if (landed) {
      const inThread = outgoing.current.get(cid)?.thread || msgsNow.current.find((x) => x.id === cid)?.thread;
      outgoing.current.delete(cid);
      drop(cid);
      const home = landed.thread || landed.id; // a reply's chat is its parent
      if (cid !== home && !inThread) {
        settledSlot.current.set(home, settledSlot.current.get(cid) || cid);
        moveDraft(cid, home);
      }
      if (real?.id) {
        for (const f of real.files || []) if (!/^(\/|https?:)/.test(f.url)) f.url = `/${f.url}`;
        setMsgs((m) => {
          const local = m.find((x) => x.id === cid);
          if (local?.localUrl) real.localUrl = local.localUrl;
          if (local?.to) real.to = local.to;
          return (
            m.some((x) => x.id === real.id) ? m.filter((x) => x.id !== cid) : m.map((x) => (x.id === cid ? real : x))
          ).sort((a, b) => a.n - b.n);
        });
        if (!real.thread) window.dispatchEvent(new Event("room:refresh"));
      }
      setThread((cur) => (cur === cid ? home : cur));
      return true;
    }
    if (r?.status === 409) {
      const payload = (await r.json().catch(() => ({}))) as { code?: string; error?: string };
      if (payload.code === "chat_frozen" || payload.code === "session_gone") {
        const sent = outgoing.current.get(cid);
        const pendingMsg = msgsNow.current.find((x) => x.id === cid);
        outgoing.current.delete(cid);
        drop(cid);
        setMsgs((m) => m.filter((x) => x.id !== cid));
        const targetThread = sent?.thread || pendingMsg?.thread || "";
        if (targetThread) {
          const targetRoot = msgsNow.current.find((x) => x.id === targetThread);
          const targetWolt = chatsByWolt(targetRoot ? [targetRoot] : [], replies, state, seen)[0]?.wolt || "";
          const unsentText = (sent && "text" in sent ? sent.text : pendingMsg?.text) || "";
          const kept = sent && ("blob" in sent || "files" in sent) ? sent : undefined;
          if (targetWolt && kept) refused.current.set(targetThread, kept);
          const keptWord = !kept
            ? ""
            : "blob" in kept
              ? " Your voice note is kept: a new chat sends it."
              : ` Your ${kept.files.length === 1 ? "file is" : `${kept.files.length} files are`} kept: a new chat sends ${kept.files.length === 1 ? "it" : "them"}.`;
          if (targetWolt) {
            setConflicts((prev) => ({
              ...prev,
              [targetThread]: {
                thread: targetThread,
                wolt: targetWolt,
                text: unsentText,
                reason: (payload.error || "This session ended before your message landed.") + keptWord,
              },
            }));
          }
        }
        window.dispatchEvent(new Event("room:refresh"));
        return false;
      }
      shown(cid, { pending: false, failed: true, progress: undefined });
      report(payload.error || "That didn't send (409).");
      return false;
    }
    shown(cid, { pending: false, failed: true, progress: undefined });
    report(
      r
        ? ((await r.json().catch(() => ({}))) as { error?: string }).error || `That didn't send (${r.status}).`
        : "Can't reach the room.",
    );
    return false;
  }
  const [outboxFor, setOutboxFor] = useState("");
  // after a reload or a closed app: notes the room never got come back, ready to send again
  useEffect(() => {
    if (!state.me) return;
    const who = state.me;
    waiting().then((list) => {
      const have = new Set(msgs.map((m) => m.cid).filter(Boolean));
      // only what you recorded: someone else signed in on this phone never sees or sends it
      const lost = list.filter((o) => {
        if (o.owner !== state.me) return false;
        if (have.has(o.cid)) {
          drop(o.cid);
          return false;
        }
        return !outgoing.current.has(o.cid);
      });
      for (const o of lost) outgoing.current.set(o.cid, o);
      if (lost.length)
        setMsgs((m) => [
          ...m,
          ...lost.map((o): Msg => {
            const to = targetTo(o);
            return {
              id: o.cid,
              cid: o.cid,
              n: after.current + 0.9,
              at: o.at,
              kind: "human",
              email: state.me,
              text: "",
              audio: "local",
              localUrl: URL.createObjectURL(o.blob),
              seconds: o.seconds,
              ...(o.peaks ? { peaks: o.peaks } : {}),
              failed: true,
              thread: o.thread,
              ...(to ? { to } : {}),
              ...(o.session ? { session: o.session } : {}),
              ...(o.origin ? { origin: o.origin } : {}),
            };
          }),
        ]);
      setOutboxFor(who);
    });
  }, [state.me]);
  retryRef.current = (cid) => retry(cid);
  function retry(cid: string) {
    const o = outgoing.current.get(cid);
    if (!o || !msgsNow.current.some((x) => x.id === cid)) return;
    if ("blob" in o) {
      if (o.owner === state.me) sendVoice(o);
    } else if ("files" in o) sendFiles(o);
    else sendTyped(o);
  }
  // shown at once, from the phone's own copies, with how far the upload has got; the room's copy takes its place when it lands
  async function files(list: File[], text: string, at: string = thread, newTarget?: ChatTarget) {
    const d = newTarget ? undefined : draftEntry(at);
    const t = newTarget || d ? undefined : at || undefined,
      cid = d ? d.id : `f${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    const tgt: ChatTarget = newTarget
      ? newTarget
      : d?.draft
        ? { wolt: d.draft, session: d.session, origin: d.origin, continued_from: d.continued_from }
        : { thread: t };
    markSentMotion(cid);
    const local = list.map((f) => ({
      name: f.name,
      type: (f.name.match(/\.([a-z0-9]{1,8})$/i)?.[1] || f.type.split("/")[1] || "").toLowerCase(),
      size: f.size,
      url: URL.createObjectURL(f),
    })); // its type as the room says it: the extension
    const to = targetTo(tgt);
    stick();
    setMsgs((m) => [
      ...m.filter((x) => x.id !== cid),
      {
        id: cid,
        cid,
        n: after.current + 0.9,
        at: Date.now() / 1000,
        kind: "human",
        email: state.me,
        text,
        files: local,
        pending: true,
        progress: "sending",
        thread: t,
        ...(to ? { to } : {}),
        ...(tgt.session ? { session: tgt.session } : {}),
        ...(tgt.origin ? { origin: tgt.origin } : {}),
      },
    ]);
    if (newTarget) setThread(cid);
    await sendFiles({ ...tgt, cid, files: list, local, text });
  }
  async function sendFiles(u: Uploaded) {
    outgoing.current.set(u.cid, u);
    shown(u.cid, { pending: true, failed: false, progress: "sending" });
    // all of them in one message, one after another in the body; their sizes tell the room where each ends
    const r = await postChatFiles(u, (part) =>
      shown(u.cid, { progress: part < 1 ? `sending ${Math.round(part * 100)}%` : "almost there" }),
    );
    if (await settle(u.cid, r)) {
      setTimeout(() => u.local.forEach((f) => URL.revokeObjectURL(f.url)), 60000); // the room's copy has loaded by then
    }
  }
  function mic(newTarget?: ChatTarget) {
    if (!navigator.mediaDevices || !window.MediaRecorder) return setError("This browser can't record here.");
    voiceTarget.current = newTarget || null;
    setMicBlocked(false);
    setListening(null);
  }
  // what you type shows at once, then becomes the room's copy as soon as the room has it (no wait for the next poll)
  async function text(t: string) {
    stick();
    const d = draftEntry(thread);
    if (d?.draft)
      return startChat(t, { [d.draft]: true }, {}, "", thread, false, {
        session: d.session,
        origin: d.origin,
        continuedFrom: d.continued_from,
      });
    const o: Typed = {
      cid: `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
      text: t,
      thread: thread || undefined,
    };
    markSentMotion(o.cid);
    setMsgs((m) => [
      ...m,
      {
        id: o.cid,
        cid: o.cid,
        n: after.current + 0.9,
        at: Date.now() / 1000,
        kind: "human",
        email: state.me,
        text: t,
        pending: true,
        thread: o.thread,
      },
    ]);
    if (!thread) setThread(o.cid); // from home, a message starts a chat: go straight into it
    sendTyped(o);
  }
  // every try carries the same name (cid), so if the room got an earlier one, it answers with that copy instead of posting again
  async function sendTyped(o: Typed) {
    outgoing.current.set(o.cid, o);
    shown(o.cid, { pending: true, failed: false });
    settle(
      o.cid,
      await postChatMessage({
        text: o.text,
        cid: o.cid,
        ...(o.thread ? { thread: o.thread } : {}),
        ...(o.title ? { title: o.title } : {}),
        ...(o.who ? { who: o.who } : {}),
        ...(o.group ? { group: true } : {}),
        ...(o.session ? { session: o.session } : {}),
        ...(o.origin ? { origin: o.origin } : {}),
        ...(o.continued_from ? { continued_from: o.continued_from } : {}),
      }),
    );
  }

  // Idempotently open (or create) the 1:1 chat for a session without re-pointing any other chat.
  async function openSession(wolt: string, name: string) {
    setWho("");
    const res = await openSessionChat(name, wolt);
    if ("error" in res) {
      report(res.error);
      return;
    }
    await refresh();
    open(res.thread);
  }

  // Start a new chat continued from an ended, frozen, unconfirmed, or conflicted chat.
  function openContinuedNewChat(opts: { wolt: string; continuedFrom: string; text?: string }) {
    setConflicts((prev) => {
      if (!(opts.continuedFrom in prev)) return prev;
      const next = { ...prev };
      delete next[opts.continuedFrom];
      return next;
    });
    const kept = refused.current.get(opts.continuedFrom);
    refused.current.delete(opts.continuedFrom);
    if (kept && "files" in kept) {
      void files(kept.files, kept.text, "", { wolt: opts.wolt, continued_from: opts.continuedFrom });
      return;
    }
    if (kept) {
      const cid = `v${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
      const o: Outgoing = {
        cid,
        owner: kept.owner,
        blob: kept.blob,
        type: kept.type,
        seconds: kept.seconds,
        ...(kept.peaks ? { peaks: kept.peaks } : {}),
        wolt: opts.wolt,
        continued_from: opts.continuedFrom,
        at: Date.now() / 1000,
      };
      markSentMotion(cid);
      setMsgs((m) => [
        ...m,
        {
          id: cid,
          cid,
          n: after.current + 0.9,
          at: o.at,
          kind: "human",
          email: state.me,
          text: "",
          pending: true,
          to: [opts.wolt],
          localUrl: URL.createObjectURL(kept.blob),
          seconds: kept.seconds,
          ...(kept.peaks ? { peaks: kept.peaks } : {}),
        },
      ]);
      setThread(cid);
      void keep(o).then(() => sendVoice(o));
      return;
    }
    if (opts.text?.trim()) {
      void startChat(opts.text.trim(), { [opts.wolt]: true }, {}, "", "", false, {
        continuedFrom: opts.continuedFrom,
      });
      return;
    }
    const nextCid = draftChat(opts.wolt, true, false, { continuedFrom: opts.continuedFrom });
    moveDraft(opts.continuedFrom, nextCid);
  }
  // your words, sent in a chat (a tapped answer, a /talk)
  function sayIn(t: string, text: string) {
    const d = draftEntry(t);
    if (d?.draft) {
      startChat(text, { [d.draft]: true }, {}, "", t, true, {
        session: d.session,
        origin: d.origin,
        continuedFrom: d.continued_from,
      });
      return;
    } // where it is shown (a tab, the map's popup) it stays
    const o: Typed = { cid: `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, text, thread: t };
    markSentMotion(o.cid);
    setMsgs((m) => [
      ...m,
      {
        id: o.cid,
        cid: o.cid,
        n: after.current + 0.9,
        at: Date.now() / 1000,
        kind: "human",
        email: state.me,
        text,
        pending: true,
        thread: t,
      },
    ]);
    sendTyped(o);
  }
  // A chat with one wolt, opened at once with nothing said: no sheet to fill in first. It is a placeholder on this page
  // only, with the name the chat will have, so the tab or screen it opens in stays the same; your first words start it
  // for real (startChat, with that name). An open placeholder for the wolt is reused unless a second chat was asked for.
  function draftChat(
    w: string,
    another = false,
    stay = false,
    opts?: { session?: string; origin?: PageOrigin; continuedFrom?: string },
  ) {
    // stay: made where it is shown (the map's popup), no tab of its own
    const old =
      !another && !opts?.origin?.page && !opts?.continuedFrom && msgs.find((m) => m.draft === w && !m.origin?.page);
    if (old) {
      if (!stay) open(old.id);
      return old.id;
    }
    const cid = `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
    setMsgs((m) => [
      ...m,
      {
        id: cid,
        cid,
        n: after.current + 0.9,
        at: Date.now() / 1000,
        kind: "human",
        email: state.me,
        text: "",
        pending: true,
        draft: w,
        ...(opts?.session ? { session: opts.session } : {}),
        ...(opts?.origin?.page ? { origin: opts.origin } : {}),
        ...(opts?.continuedFrom ? { continued_from: opts.continuedFrom } : {}),
      },
    ]);
    if (!stay) open(cid);
    return cid;
  }
  // a chat started from the new-chat sheet: the first message carries who's in, so the agents picked hear it too
  async function startChat(
    t: string,
    agents: Record<string, boolean>,
    _people: Record<string, boolean>,
    title = "",
    cid = "",
    stay = false,
    opts?: { session?: string; origin?: PageOrigin; continuedFrom?: string },
  ) {
    // people: not kept by the room yet
    closeStarting();
    // every agent's place in it, as chosen, so the chat starts with exactly that audience (the room asks permission
    // only for a real change from where an agent already stands)
    const picked = Object.keys(agents).filter((w) => agents[w]);
    const who: Record<string, "in" | "paused"> = {};
    for (const w of picked) who[w] = "in"; // in the order picked: the first one leads a group
    for (const w of state.members.wolts) if (!(w.wolt in who)) who[w.wolt] = agents[w.wolt] ? "in" : "paused";
    const group = picked.length >= 2; // a lodge phone: you + several wolts
    const o: Typed = {
      cid: cid || `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
      text: t,
      ...(title ? { title } : {}),
      ...(Object.keys(who).length ? { who } : {}),
      ...(group ? { group: true } : {}),
      ...(!group && opts?.session ? { session: opts.session } : {}),
      ...(!group && opts?.origin?.page ? { origin: opts.origin } : {}),
      ...(!group && opts?.continuedFrom ? { continued_from: opts.continuedFrom } : {}),
    };
    markSentMotion(o.cid);
    setMsgs((m) => [
      ...m.filter((x) => x.id !== o.cid),
      {
        id: o.cid,
        cid: o.cid,
        n: after.current + 0.9,
        at: Date.now() / 1000,
        kind: "human",
        email: state.me,
        text: t,
        pending: true,
        ...(picked.length ? { to: picked } : {}),
        ...(title ? { title } : {}),
        ...(!group && opts?.session ? { session: opts.session } : {}),
        ...(!group && opts?.origin?.page ? { origin: opts.origin } : {}),
      },
    ]);
    if (!stay) setThread(o.cid);
    await sendTyped(o);
  }
  // renaming a chat shows at once here; everyone else gets it with the room's next update. An empty name: back to its first one.
  const [, renamed] = useState(0);
  const guestMe = !!state.members.people.find((p) => p.email === state.me)?.guest;
  async function renameChat(t: string, n: string) {
    const was = named[t];
    if (n) named[t] = n;
    else delete named[t];
    renamed((x) => x + 1);
    const err = await say("/api/rename", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ thread: t, name: n }),
    });
    if (err) {
      if (was) named[t] = was;
      else delete named[t];
      renamed((x) => x + 1);
      report(err);
    }
  }
  const me = state.members.wolts.find((w) => w.owner === state.me);
  // a lodge phone: the open chat's wolt, the session it talks to now (the one its connector last named), its terminal
  const chatNow = () => {
    const list = root ? [root, ...(replies.get(thread) || [])] : [],
      w = chatsByWolt(root ? [root] : [], replies, state, seen)[0]?.wolt || "";
    return {
      w,
      ses:
        (thread && state.sessions?.[thread]) ||
        root?.session ||
        list.filter((m) => m.meta?.session).at(-1)?.meta?.session ||
        "",
      term: (w && chatTerm(thread, w).link) || undefined,
    };
  };
  // a chat's terminal, by the one rule (opener.ts terminalFor), and opened where opener.ts says: framed in its dock tab
  // when the lodge allows it, else in the browser (medium and phone always)
  // never beside a terminal framed from this page's own address: a site framed with its scripts could send its frame
  // to a wolt's site here, which the lock then lets through, and that site would reach this page
  const termHere = state.terminal_here && framesOwn ? location.origin : "";
  // a lodge phone: the lodge's own shell (its `main` terminal), framed over the page where the lodge frames terminals
  const lodgeShell =
    state.lodge && termHere
      ? () => setTermOver({ url: `${termHere}/tui?session=main&view=terminal`, wolt: "", name: "the lodge" })
      : undefined;
  const lodgeBase = wrapper.on && !termHere ? elsewhere(state.lodge_url) : "";
  // (termHere, above: the lodge's own page, its terminal page at this address, and a lock that lets it frame that)
  const chatTerm = (id: string, wolt: string) =>
    terminalFor(
      msgs.filter((m) => m.id === id || m.thread === id),
      wolt,
      lodgeBase,
      termHere,
      state.sessions?.[id],
    );
  // the whole site of a one-wolt chat's wolt, at the https address its terminal is at (else the lodge's own)
  const siteUrl = (id: string, wolt: string) => {
    const terminal = msgs
      .filter((m) => m.id === id || m.thread === id)
      .filter((m) => m.terminal)
      .at(-1)?.terminal;
    try {
      const url = new URL(terminal ? new URL(terminal).origin : elsewhere(state.lodge_url));
      return url.protocol === "https:" ? `${url.origin}/wolt/${encodeURIComponent(wolt)}/site/` : "";
    } catch {
      return "";
    }
  };
  // A page, a site or a terminal opens where opener.ts says. A new browser tab is opened here; the dock's tabs, sides
  // and faces by the dock; a page off the dock in the tray when it is up, else full screen (both are paging).
  const openHere = (s: Shown, from: From) => {
    const p = placeOf(s, {
      layout: dockRef.current ? "dock" : roomy ? "medium" : "phone",
      from,
      trayOpen: sheet,
      ...(s.kind === "terminal"
        ? { terminal: chatTerm(s.thread, s.wolt) }
        : s.kind === "site" && from === "command" && s.thread
          ? { siteUrl: siteUrl(s.thread, s.wolt) }
          : {}),
    });
    if (p.at === "window") return void window.open(p.url, "_blank", "noopener");
    if (s.kind === "terminal" && p.at === "overlay" && p.url) return void setTermOver({ url: p.url, wolt: s.wolt });
    if (p.at === "none") return void (s.kind === "site" && report("Site link is unavailable for this chat."));
    if (dockRef.current) return dockRef.current.open(s, from);
    if (s.kind === "page") setPaging(s.id);
  };
  const openQuoteDraft = (wolt: string, origin: PageOrigin) => {
    const current = chatNow();
    const defaultSes = thread && current.w === wolt && current.ses ? current.ses : "recent";
    if (sheetOn) setTray({ on: false, at: "" });
    draftChat(wolt, true, false, { session: defaultSes, origin });
  };
  // a wolt's site, drawn one way everywhere: live from the lodge's own address when this page may frame it, else sealed.
  // On the lodge's own page (its lock lets it frame its own address, termHere) the site is framed live from that same
  // address: the owner's own wolts' pages run with their scripts, as they do in a tab of their own. The lodge trusts
  // its own wolts here; a stricter pass gives sites an address of their own.
  const liveHere = Boolean(termHere) && Boolean(state.lodge);
  const siteFor = (wolt: string, answer?: (text: string) => void, full?: string) =>
    lodgeBase || liveHere ? (
      <TrustedSite
        key={wolt}
        base={lodgeBase}
        wolt={wolt}
        answer={answer}
        onQuote={(origin) => openQuoteDraft(wolt, origin)}
      />
    ) : (
      <SiteView key={wolt} wolt={wolt} full={full} answer={answer} />
    );
  const openTerminal = (id: string, wolt: string, from: From) => openHere({ kind: "terminal", wolt, thread: id }, from);
  const lodgeGroup = (id: string) => Boolean(state.lodge && id && state.groups?.[id]); // a group chat on the lodge's own phone
  // Execute native shortcuts without putting a command message into the conversation.
  function runLodgeCommand(
    action: "new" | "sessions" | "kill" | "apps" | "terminal" | "site" | "wolts",
    id: string,
    wolt: string,
  ) {
    if (id && state.groups?.[id]) {
      // a group: the lodge's apps, and its wolts' own card (pause one here, open its terminal) in the chat's head
      if (action === "apps") setAppsOpen(true);
      else if (action === "wolts") window.dispatchEvent(new CustomEvent(GROUP_SEATS_EVENT, { detail: id }));
      else report("Choose a one-wolt chat first.");
      return;
    }
    if (!id || !wolt || action === "wolts") return report("Choose a one-wolt chat first.");
    const stream = state.lodge ? buildSessionStream(id, roots, replies, state, seen) : null;
    if ((action === "new" || action === "sessions") && stream?.mode === "thread" && !stream.isDraft) {
      return report("This thread stays on its bound session.");
    }
    if (action === "new") {
      if (draftEntry(id)) {
        setMsgs((m) => m.map((x) => (x.id === id ? { ...x, session: "new" } : x)));
        return;
      }
      const listNow = msgs.filter((m) => m.id === id || m.thread === id);
      const boundNow =
        state.sessions?.[id] ||
        listNow[0]?.session ||
        listNow.filter((m) => m.meta?.session).at(-1)?.meta?.session ||
        "";
      setNewSessionModal({ wolt, fromThread: id, fromSession: boundNow });
      return;
    }
    setThread(id);
    if (action === "apps") {
      setAppsOpen(true);
      return;
    }
    if (action === "site") return openHere({ kind: "site", wolt, thread: id }, "command"); // the whole site, in a browser tab
    if (action === "terminal") {
      openTerminal(id, wolt, "command");
      return;
    }
    setWho("w:" + wolt);
  }
  // a lodge phone chat is you and its own wolts: @ offers the group's members, or the one wolt this chat is with. Naming another does nothing there
  const tagWolts = thread
    ? (() => {
        const g = state.groups?.[thread],
          names = g ? g.members : [chatNow().w];
        return state.members.wolts.filter((w) => names.includes(w.wolt));
      })()
    : state.members.wolts;
  const threadWhy = waitWhy(thread);
  const activeNow = chatNow();
  const threadConflict = thread ? conflicts[thread] : undefined;
  const threadReadOnly = Boolean(state.lodge && thread && !state.groups?.[thread] && isReadOnlyChat(thread, state));
  const composer = (
    <>
      {state.lodge && thread && activeNow.w && !state.groups?.[thread] && (
        <ChatStatusFooter
          thread={thread}
          wolt={activeNow.w}
          session={activeNow.ses}
          state={state}
          conflict={threadConflict}
          onNewChat={openContinuedNewChat}
          onDismissConflict={() =>
            setConflicts((prev) => {
              refused.current.delete(thread);
              const next = { ...prev };
              delete next[thread];
              return next;
            })
          }
        />
      )}
      {!threadReadOnly && !threadConflict && (
        <>
          {threadWhy && waitShown[chatKey] && (
            <div
              role="status"
              data-composer-wait
              className="flex-none px-4 py-1.5 bg-acc-soft border-t border-acc font-mono text-xs text-acc"
            >
              {threadWhy}
            </div>
          )}
          <Composer
            key={chatKey || "main"}
            draft={thread || "main"}
            wolts={tagWolts}
            people={state.members.people}
            working={state.working || {}}
            host={state.host}
            me={state.me}
            canSend={!threadWhy}
            onNeedTarget={() => setWaitShown((s) => ({ ...s, [chatKey]: true }))}
            onText={text}
            onFiles={(f, t) => files(f, t)}
            onMic={() => mic()}
            lodgeCommandsAllowed={!!thread && (!!activeNow.w || lodgeGroup(thread))}
            groupCommands={lodgeGroup(thread)}
            onLodgeCommand={(action) => runLodgeCommand(action, thread, activeNow.w)}
            terminalAvailable={!!activeNow.term}
            actions={!!thread && (!state.groups?.[thread] || lodgeGroup(thread))}
            placeholder={thread ? "$ message this chat" : "$ start a new chat…"}
          />
        </>
      )}
    </>
  );
  // one set of pieces for every screen: the chats list, the chat, the side pane. Side by side on a computer, one at a time on a phone
  const twoPane = roomy;
  const [inviting, setInviting] = useState(false);
  // Escape closes whatever pops up on top (a page, a card, the new chat sheet, the menu…), the top one first. Not the chat itself.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || viewing || listening !== false) return; // the picture viewer closes itself; Escape does nothing while recording
      if (termOver) setTermOver(null);
      else if (paging) setPaging("");
      else if (appsOpen) setAppsOpen(false);
      else if (wolves) setWolves(null);
      else if (newSessionModal) setNewSessionModal(null);
      else if (sessions) setSessions(null);
      else if (who) setWho("");
      else if (starting) {
        voiceTarget.current = null;
        setMicBlocked(false);
        setStarting(false);
        setOnly("");
      } else if (micBlocked) {
        voiceTarget.current = null;
        setMicBlocked(false);
      } else if (adding) setAdding(false);
      else if (menu) setMenu(false);
      else return;
      e.preventDefault();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [
    viewing,
    listening,
    termOver,
    paging,
    appsOpen,
    wolves,
    newSessionModal,
    sessions,
    who,
    starting,
    micBlocked,
    adding,
    menu,
  ]);
  const deskChats = chatsByWolt(roots, replies, state, seen),
    deskTabs = tabs.map((id) => deskChats.find((c) => c.id === id)).filter((c) => !!c);
  keys.current.ids = deskOrder(deskChats).map((c) => c.id);
  keys.current.tabs = deskTabs.map((c) => c.id);
  keys.current.list = () => {
    if (thread) shutList(false);
    else place("messages");
  };
  keys.current.on = true;
  const lodgeDesk = twoPane; // a lodge phone on a wide screen: the rail, a home, and pages beside the chat
  // The tray: what the open chat's wolt has to show you. Its site, and the pages it sent in this chat, newest first.
  const trayWolt = thread ? chatNow().w : "";
  const trayMem = useSide(thread); // what this chat's tray (or dock side) was on, and the pages taken off it: side.ts, kept on this device
  const trayPages = (() => {
    const seenIds = new Set<string>(trayMem.off || []),
      out: { id: string; title: string }[] = [];
    for (const m of [...(root ? [root, ...(replies.get(thread) || [])] : [])].reverse())
      if (m.page && !seenIds.has(m.page.id)) {
        seenIds.add(m.page.id);
        out.push({ id: m.page.id, title: m.page.title || "Page" });
      }
    return out;
  })();
  const trayItems = [
    ...trayPages.slice(0, 8).map((p) => ({ key: "p:" + p.id, label: p.title })),
    ...(paging && !trayPages.slice(0, 8).some((p) => p.id === paging)
      ? [{ key: "p:" + paging, label: trayPages.find((p) => p.id === paging)?.title || "Page" }]
      : []),
  ];
  // the wolt's site, pinned at the end of the tray's tabs. It opens in a tab of its own, at the lodge's address: the phone's page frames nothing
  const traySite = (() => {
    const term = thread ? chatNow().term : "";
    try {
      const u = term ? new URL(term) : null;
      return u && u.protocol === "https:" && trayWolt ? `${u.origin}/wolt/${encodeURIComponent(trayWolt)}/site/` : "";
    } catch {
      return "";
    }
  })();
  const trayAt = paging ? "p:" + paging : siteOn && trayWolt ? "site" : "";
  const pickTray = (key: string) => {
    setSide(thread, { at: key });
    setTray((t) => ({ ...t, at: key }));
  };
  const dropTray = (key: string) => {
    const id = key.slice(2);
    setSide(thread, { off: [...(trayMem.off || []), id], ...(paging === id ? { at: undefined } : {}) });
    if (paging === id) setPaging("");
  };
  const sheet = !broad && !!thread && sheetOn; // the tray, as a sheet over the chat
  // the sheet opens on what it was on for this chat, else the newest page, else the wolt's site
  const openTray = () => {
    const want = trayMem.at || "";
    const at =
      want === "site" && trayWolt
        ? want
        : want.startsWith("p:") && trayPages.some((p) => "p:" + p.id === want)
          ? want
          : tray.at || (trayPages[0] ? "p:" + trayPages[0].id : trayWolt ? "site" : "");
    setTray({ on: true, at });
  };
  const closeTray = () => setTray({ on: false, at: "" });
  const trayAnswer = (text: string) => {
    const t = thread;
    closeTray();
    sayIn(t, text);
  }; // words the site offers to send: back to the chat, sent
  useEffect(() => {
    if (sheetOn) closeTray();
  }, [thread]); // the sheet belongs to the chat it was opened on
  useEffect(() => {
    if (wide) closeTray();
  }, [wide]); // and to the narrow screen: the dock coming up puts it away, so narrowing again doesn't bring back a stale one
  // the tray follows the wolt: a page that arrives in the open chat while the tray is out takes the tray, as a push to its viewport would
  const newest = useRef<{ thread: string; id: string }>({ thread: "", id: "" });
  useEffect(() => {
    const id = trayPages[0]?.id || "",
      was = newest.current;
    newest.current = { thread, id };
    if (was.thread === thread && id && id !== was.id && sheet) {
      setSide(thread, { at: "p:" + id });
      setPaging(id);
    }
  }, [thread, trayPages[0]?.id]);
  // an open tray is never empty: with nothing picked, it takes the newest page, or else the wolt's site
  // Not under the dock: this hook still runs there (a sheet left open while the window widened)
  useEffect(() => {
    if (dockRef.current) return;
    if (!sheet || paging || siteOn) return;
    if (trayPages[0]) setPaging(trayPages[0].id);
    else if (trayWolt) setTray((t) => ({ ...t, at: "site" }));
  }, [sheet, thread, paging, siteOn, trayPages[0]?.id]);
  const unifiedChatSheet = () => {
    if (!unifiedWolt) return null;
    const { wolt, focus, target } = unifiedWolt;
    const totalMsgs = deskChats
      .filter((c) => !c.group && c.wolt === wolt)
      .reduce((n, c) => n + 1 + (replies.get(c.id)?.length || 0), 0);
    return (
      <ThreadSheet
        key={`wolt:${wolt}`}
        link={state.lodge ? lodgeLink : undefined}
        back={!roomy}
        name={woltName(wolt, state.members.wolts)}
        color={woltColor(wolt, state.members.wolts)}
        count={Math.max(0, totalMsgs - 1)}
        close={() => setUnifiedWolt(null)}
      >
        <UnifiedWoltView
          wolt={wolt}
          focusChatId={focus}
          targetChatId={target}
          state={state}
          chats={deskChats}
          replies={replies}
          onFocusChat={(id) => setUnifiedWolt((u) => (u ? { ...u, focus: id, target: id || u.target } : u))}
          onTargetChat={(id) => setUnifiedWolt((u) => (u ? { ...u, target: id } : u))}
          onOpenThread={open}
          onNewSession={(opts) => setNewSessionModal(opts)}
          onMarkRead={mark}
          renderFocusBar={(focusChat, focusSession) => {
            const term = chatTerm(focusChat.id, wolt);
            return (
              <ChatSessionBar
                thread={focusChat.id}
                wolt={wolt}
                session={focusSession}
                state={state}
                terminal={term.link || undefined}
                onTerminal={term.frame ? () => openTerminal(focusChat.id, wolt, "list") : undefined}
                onNewSession={() => setNewSessionModal({ wolt, fromThread: focusChat.id, fromSession: focusSession })}
                onOpenThread={open}
              />
            );
          }}
          renderFeed={({ list, place: feedPlace, unifiedMeta, targetThreadId, onPickSession }) => (
            <ChatView
              list={list}
              seen={seen}
              ctx={{ ...ctx, rows: true }}
              state={state}
              stick={stickThread}
              place={feedPlace}
              unifiedMeta={unifiedMeta}
              targetThreadId={targetThreadId}
              onPickSession={onPickSession}
            />
          )}
          renderComposer={composerFor}
        />
      </ThreadSheet>
    );
  };
  const chatSheet = () => {
    const stream = state.lodge && thread ? buildSessionStream(thread, roots, replies, state, seen) : null;
    const solo = Boolean(state.lodge && thread && activeNow.w && !state.groups?.[thread]);
    const groupBar = Boolean(state.lodge && thread && state.groups?.[thread]) && !roomy; // and a group's head holds its seats
    const oneBar = solo && !roomy; // on a phone the chat's head and its session line are one bar
    const tray = !broad && trayWolt ? { on: sheet, flip: openTray, label: `What ${trayWolt} shows you` } : undefined;
    const trayButton = tray ? (
      <IconButton
        press="none"
        label={tray.label}
        size="sm"
        tone="plain"
        icon={<PanelRight size={15} aria-hidden />}
        onClick={tray.flip}
      />
    ) : undefined;
    const sessionBar = (bare: boolean, rename?: () => void, name?: string) => (
      <ChatSessionBar
        thread={thread}
        wolt={activeNow.w}
        session={activeNow.ses}
        state={state}
        terminal={activeNow.term}
        onTerminal={
          activeNow.term && chatTerm(thread, activeNow.w).frame
            ? () => openTerminal(thread, activeNow.w, "list")
            : undefined
        }
        onNewSession={() => setNewSessionModal({ wolt: activeNow.w, fromThread: thread, fromSession: activeNow.ses })}
        onOpenThread={open}
        bare={bare}
        name={name}
        onRename={rename}
        link={bare && lodgeLink && lodgeLink.state !== "connected" ? <LinkPill link={lodgeLink} bare /> : undefined}
        extra={bare ? trayButton : undefined}
      />
    );
    return (
      <ThreadSheet
        key={chatKey}
        link={state.lodge ? lodgeLink : undefined}
        back={!roomy}
        name={threadTitle(root)}
        onRename={guestMe ? undefined : (n) => renameChat(thread, n)}
        color={threadColor(thread)}
        count={(replies.get(thread) || []).length}
        close={() => {
          const was = thread;
          setThread((t) => (t === was ? "" : t));
        }}
        side={tray}
        nameInLine={oneBar}
        under={
          oneBar
            ? (rename, name) => sessionBar(true, guestMe ? undefined : rename, name)
            : groupBar
              ? (rename) => (
                  <GroupSeatsBar
                    thread={thread}
                    state={state}
                    onTerminal={(w, ses) => {
                      // each seat's terminal is its own session's, at this page's address where the lodge frames it
                      if (termHere) {
                        const url = new URL("/tui", termHere);
                        url.searchParams.set("session", ses.name);
                        url.searchParams.set("view", "terminal");
                        setTermOver({ url: url.href, wolt: w });
                      } else if (ses.terminal) window.open(ses.terminal, "_blank", "noopener");
                    }}
                    onRename={guestMe ? undefined : rename}
                    controls={!guestMe}
                    extra={trayButton}
                    link={lodgeLink && lodgeLink.state !== "connected" ? <LinkPill link={lodgeLink} bare /> : undefined}
                  />
                )
              : undefined
        }
      >
        {solo && !oneBar && sessionBar(false)}
        <ChatView
          list={stream ? stream.list : root ? [root, ...(replies.get(thread) || [])] : []}
          replies={stream?.branchReplies}
          branches={stream?.branchIds}
          seen={seen}
          open={stream?.mode === "stream" ? open : undefined}
          divider={
            stream?.mode === "thread" && !stream.isDraft ? replyCount(replies.get(thread)) || undefined : undefined
          }
          header={
            stream ? (
              <SessionContextBar
                stream={stream}
                onOpenThread={open}
                onBackToSession={() => {
                  if (stream.parentChatId) open(stream.parentChatId);
                  else if (stream.wolt && stream.session)
                    draftChat(stream.wolt, false, false, { session: stream.session });
                }}
                onPickDraftSession={
                  stream.isDraft && stream.wolt
                    ? () =>
                        setSessions({
                          wolt: stream.wolt,
                          current: stream.session === "recent" || stream.session === "new" ? "" : stream.session,
                          terminal: chatNow().term,
                        })
                    : undefined
                }
                draftSessionLabel={shortSession(stream.wolt, stream.session || "recent")}
              />
            ) : undefined
          }
          ctx={{ ...ctx, rows: true }}
          state={state}
          stick={stickThread}
          place={thread}
          need={target.current?.t ? target.current.m : undefined}
        />
        {state.lodge && thread && activeNow.w && !state.groups?.[thread] && (
          <ChatContinuationFooter thread={thread} wolt={activeNow.w} state={state} onOpenThread={open} />
        )}
        {composer}
      </ThreadSheet>
    );
  };
  const pageView = (docked: boolean) =>
    paging ? (
      <PageViewer
        key={paging}
        docked={docked}
        id={paging}
        mark={state.pages?.[paging]}
        ctx={ctx}
        close={() => (docked ? closeTray() : setPaging(""))}
      />
    ) : null; // in the tray, a page's own × puts the tray away
  // the sheets a chat's message box opens (sessions, apps) and the recorder: the usual desk and the dock both show them
  const sheets = (
    <>
      {peeking && chatTerm(peeking.place, peeking.wolt).frame && (
        <PeekWindow
          name={woltName(peeking.wolt, state.members.wolts)}
          frame={chatTerm(peeking.place, peeking.wolt).frame}
          size={peeking.size}
          onClose={() => setPeeking(null)}
          onDive={() => {
            setPeeking(null);
            peeking.dive();
          }}
        />
      )}
      {termOver && (
        <TerminalOver url={termOver.url} wolt={termOver.wolt} name={termOver.name} onClose={() => setTermOver(null)} />
      )}
      {newSessionModal && (
        <NewSessionModelSheet
          wolt={newSessionModal.wolt}
          woltObj={state.members.wolts.find((w) => w.wolt === newSessionModal.wolt)}
          fromThread={newSessionModal.fromThread}
          fromSession={newSessionModal.fromSession}
          onClose={() => setNewSessionModal(null)}
          onCreated={(res) => {
            void refresh().then(() => {
              if (unifiedWolt && unifiedWolt.wolt === newSessionModal.wolt) {
                setUnifiedWolt((u) => (u ? { ...u, focus: u.focus ? res.thread : null, target: res.thread } : u));
              } else {
                open(res.thread);
              }
            });
          }}
        />
      )}
      {sessions && (
        <SessionSheet
          wolt={sessions.wolt}
          current={sessions.current}
          terminal={sessions.terminal}
          onClose={() => setSessions(null)}
          onTerminal={
            thread && chatTerm(thread, sessions.wolt).frame
              ? () => {
                  const t = thread,
                    w = sessions.wolt;
                  setSessions(null);
                  openTerminal(t, w, "list");
                }
              : undefined
          }
          onNew={() => {
            const t = thread;
            setSessions(null);
            if (!t) return;
            if (draftEntry(t)) setMsgs((m) => m.map((x) => (x.id === t ? { ...x, session: "new" } : x)));
            else setNewSessionModal({ wolt: sessions.wolt, fromThread: t, fromSession: sessions.current });
          }}
          onPick={(name) => {
            const t = thread;
            setSessions(null);
            if (!t) return;
            if (draftEntry(t)) setMsgs((m) => m.map((x) => (x.id === t ? { ...x, session: name } : x)));
            else if (name !== sessions.current) void openSession(sessions.wolt, name);
          }}
        />
      )}
      {appsOpen && (
        <AppsSheet
          onClose={() => setAppsOpen(false)}
          onOpen={(a) => {
            setAppsOpen(false);
            window.open(appLink(a), "_blank", "noopener");
          }}
        />
      )}
      {lodgeSettings && (
        <LodgeSettings
          onClose={() => setLodgeSettings(false)}
          wolts={state.members.wolts}
          onAsk={(wolt, text) => {
            setLodgeSettings(false);
            startChat(text, { [wolt]: true }, {});
          }}
        />
      )}
      {wolves && <WolvesSheet wolts={state.members.wolts} focusWolt={wolves.wolt} onClose={() => setWolves(null)} />}
      {starting && (
        <ToSheet
          ctx={ctx}
          wolts={state.members.wolts}
          working={state.working || {}}
          status={state.status}
          only={only || undefined}
          hasChat={(w) => Boolean(pickPreferredWoltChat(w, chatsByWolt(roots, replies, state, seen), state))}
          onOpen={(w) => {
            const dm = pickPreferredWoltChat(w, chatsByWolt(roots, replies, state, seen), state);
            closeStarting();
            if (dm) open(dm.id);
          }}
          onStart={startChat}
          onFiles={(f, t, tgt) => {
            closeStarting();
            files(f, t, "", tgt);
          }}
          onMic={(tgt) => mic(tgt)}
          onTargetChange={clearMicPrompt}
          onClose={closeStarting}
        />
      )}
    </>
  );
  // a picture opened full size: drawn over the phone's page and over the dock alike
  const viewer = viewing && (
    <Viewer urls={viewing.urls} names={viewing.names} at={viewing.at} close={() => setViewing(null)} />
  );
  const voiceUi = (
    <>
      {error && (
        <div
          onClick={() => setError("")}
          className="absolute left-1/2 -translate-x-1/2 bottom-[calc(76px+env(safe-area-inset-bottom))] z-popover font-mono text-xs bg-panel text-acc border border-acc px-3 py-1.5 rounded-lg cursor-pointer shadow-raise"
        >
          &gt; {error}
        </div>
      )}
      {listening !== false && (
        <Listening
          sprite={woltFace(me?.wolt, me?.creature)}
          audio={listening}
          onSend={voiceStart}
          onDone={voice}
          onBlocked={() => setMicBlocked(true)}
        />
      )}
      {/* An app on the home screen can lose the mic and never ask again until it starts over. A tap asks again;
          if the phone still says no, reloading starts the page over, which brings its question back without quitting the app. */}
      {micBlocked && (
        <div
          role="alert"
          className="absolute inset-x-3 bottom-[calc(76px+env(safe-area-inset-bottom))] z-popover max-w-[480px] mx-auto rounded-xl border-2 border-acc bg-panel p-3 shadow-[0_4px_14px_#18100a33]"
        >
          <div className="font-mono text-ui font-semibold text-acc">The mic isn't allowed right now</div>
          <div className="text-ui text-dim mt-0.5">
            Ask again, or reload the app so your phone asks you. If it still says no, allow the microphone for this site
            in your phone's settings.
          </div>
          <div className="flex gap-2 mt-2.5">
            <button
              type="button"
              onClick={() => mic(voiceTarget.current || undefined)}
              className="flex-1 rounded-lg border-0 bg-acc text-white font-mono font-semibold text-ui py-2 cursor-pointer"
            >
              Ask again
            </button>
            <button
              type="button"
              onClick={() => location.reload()}
              className="flex-1 rounded-lg border border-acc bg-transparent text-acc font-mono font-semibold text-ui py-2 cursor-pointer"
            >
              Reload app
            </button>
            <button
              type="button"
              aria-label="Close"
              onClick={clearMicPrompt}
              className="w-9 rounded-lg border border-line bg-transparent text-dim cursor-pointer"
            >
              ✕
            </button>
          </div>
        </div>
      )}
    </>
  );
  // the real message box for one chat, wherever that chat is shown (a dock tab): its words, files, voice and tray go to that chat
  const composerFor = (c: Chat) => {
    const why = waitWhy(c.id),
      slot = settledSlot.current.get(c.id) || c.root.cid || c.id;
    const chatSes =
      state.sessions?.[c.id] ||
      c.root.session ||
      [c.root, ...(replies.get(c.id) || [])].filter((m) => m.meta?.session).at(-1)?.meta?.session ||
      "";
    const conflict = conflicts[c.id];
    const readOnly = Boolean(state.lodge && !c.group && isReadOnlyChat(c.id, state));
    return (
      <>
        {state.lodge && c.wolt && !c.group && (
          <ChatStatusFooter
            thread={c.id}
            wolt={c.wolt}
            session={chatSes}
            state={state}
            conflict={conflict}
            onNewChat={openContinuedNewChat}
            onDismissConflict={() =>
              setConflicts((prev) => {
                refused.current.delete(c.id);
                const next = { ...prev };
                delete next[c.id];
                return next;
              })
            }
          />
        )}
        {!readOnly && !conflict && (
          <>
            {why && waitShown[slot] && (
              <div
                role="status"
                data-composer-wait
                className="flex-none px-4 py-1.5 bg-acc-soft border-t border-acc font-mono text-xs text-acc"
              >
                {why}
              </div>
            )}
            <Composer
              key={slot}
              draft={c.id}
              wolts={state.members.wolts.filter((w) => (c.group || [c.wolt]).includes(w.wolt))}
              people={state.members.people}
              working={state.working || {}}
              host={state.host}
              me={state.me}
              canSend={!why}
              onNeedTarget={() => setWaitShown((s) => ({ ...s, [slot]: true }))}
              onText={(t) => sayIn(c.id, t)}
              onFiles={(f, t) => files(f, t, c.id)}
              onMic={() => {
                if (!unifiedWolt) setThread(c.id);
                mic({ thread: c.id });
              }}
              lodgeCommandsAllowed={c.group ? lodgeGroup(c.id) : !!c.wolt}
              groupCommands={lodgeGroup(c.id)}
              onLodgeCommand={(action) => runLodgeCommand(action, c.id, c.wolt)}
              terminalAvailable={!c.group && !!chatTerm(c.id, c.wolt).link}
              actions={!c.group || lodgeGroup(c.id)}
              placeholder="$ message this chat"
            />
          </>
        )}
      </>
    );
  };

  const room = (
    <div className="h-full flex relative bg-paper" {...menuSwipe.screen}>
      <div className="flex-1 min-h-0 min-w-0 flex relative">
        {/* on a phone the chat list stays underneath an open chat, so swiping the chat away shows where you're going */}
        {lodgeDesk && (
          <Rail
            at={hasOpenChat ? "messages" : spot}
            waiting={chatsByWolt(roots, replies, state, seen).filter((c) => c.fresh && c.last.kind === "wolt").length}
            onHome={() => {
              setThread("");
              setUnifiedWolt(null);
              place("home");
            }}
            onMessages={() => {
              if (hasOpenChat) shutList(!listShut);
              else place("messages");
            }}
            onWolts={() => {
              setThread("");
              setUnifiedWolt(null);
              place("wolts");
            }}
            onApps={() => setAppsOpen(true)}
            onWolves={state.lodge ? () => setWolves({}) : undefined}
            onSettings={state.lodge ? () => setLodgeSettings(true) : undefined}
            onShell={lodgeShell}
            onMenu={() => setMenu(!menu)}
          />
        )}
        {!roomy ? (
          <>
            <div
              className="flex-1 min-w-0 flex"
              aria-hidden={hasOpenChat ? true : undefined}
              inert={hasOpenChat}
              data-covered={covered || undefined}
            >
              <Covered.Provider value={covered}>
                <Sidebar
                  full
                  home={homeView}
                  onRefresh={refresh}
                  onInvite={() => setInviting(true)}
                  state={state}
                  ctx={ctx}
                  roots={roots}
                  replies={replies}
                  seen={seen}
                  current={thread}
                  title={state.title || "shell"}
                  menu={menu}
                  onMenu={() => setMenu(!menu)}
                  onOpen={open}
                  onNew={() => setStarting(true)}
                  onPick={setWho}
                  onAgent={() => setAdding(true)}
                />
              </Covered.Provider>
            </div>
            {hasOpenChat && !mapChat && (
              <div ref={swipe.el} {...swipe.handlers} className="absolute inset-0 z-[20] min-w-0 flex bg-paper">
                <div className="flex-1 min-w-0 relative">{unifiedWolt ? unifiedChatSheet() : chatSheet()}</div>
              </div>
            )}
          </>
        ) : lodgeDesk ? (
          (() => {
            if (hasOpenChat ? listShut : spot !== "messages") return null;
            return (
              <DeskList
                state={state}
                ctx={ctx}
                chats={deskChats}
                current={thread}
                currentWolt={unifiedWolt?.wolt}
                onCollapse={hasOpenChat ? () => shutList(true) : undefined}
                onOpen={open}
                onOpenWoltChat={openWoltChat}
                onOpenSession={(wolt, name) => void openSession(wolt, name)}
                onNew={() => setStarting(true)}
                onWolt={toWolt}
                onHello={hello}
              />
            );
          })()
        ) : (
          <Sidebar
            home={homeView}
            onInvite={() => setInviting(true)}
            state={state}
            ctx={ctx}
            roots={roots}
            replies={replies}
            seen={seen}
            current={thread}
            title={state.title || "shell"}
            menu={menu}
            onMenu={() => setMenu(!menu)}
            onOpen={open}
            onNew={() => setStarting(true)}
            onPick={setWho}
            onAgent={() => setAdding(true)}
          />
        )}
        {twoPane && (
          <div className="flex-1 min-w-0 relative flex">
            {unifiedWolt ? (
              <div className="flex-1 min-w-0 relative">{unifiedChatSheet()}</div>
            ) : thread ? (
              <>
                {lodgeDesk ? (
                  <div className="flex-1 min-w-0 flex flex-col">
                    <ChatTabs
                      tabs={deskTabs}
                      current={thread}
                      state={state}
                      ctx={ctx}
                      onOpen={open}
                      onClose={closeTab}
                    />
                    <div className="flex-1 min-h-0 relative">{chatSheet()}</div>
                  </div>
                ) : (
                  <div className="flex-1 min-w-0 relative">{chatSheet()}</div>
                )}
              </>
            ) : lodgeDesk && spot === "home" ? (
              <LodgeHome
                state={state}
                chats={chatsByWolt(roots, replies, state, seen)}
                onOpen={open}
                onWolt={card}
                onHello={hello}
              />
            ) : lodgeDesk && spot === "wolts" ? (
              <WoltsPage
                state={state}
                ctx={ctx}
                chats={chatsByWolt(roots, replies, state, seen)}
                onWolt={card}
                onMade={toWolt}
                strip={
                  <WoltStrip
                    left
                    only={state.members.wolts.map((w) => w.wolt)}
                    state={state}
                    person={person}
                    open
                    onPick={setWho}
                  />
                }
              />
            ) : (
              <div className="flex-1 h-full grid place-items-center text-center px-8">
                <div>
                  <div className="font-mono text-acc font-semibold">Pick a chat</div>
                  <div className="text-dim text-ui mt-1">or start a new one.</div>
                </div>
              </div>
            )}
          </div>
        )}
        {sheet && (
          <div className="fixed inset-0 z-overlay flex flex-col bg-paper pt-[env(safe-area-inset-top)] animate-[fadein_.15s_ease-out]">
            <TrayTabs
              items={[...(trayWolt ? [{ key: "site", label: "Site" }] : []), ...trayItems]}
              at={trayAt}
              wolt={trayWolt}
              site={!!trayWolt}
              sheet
              onPick={pickTray}
              onMin={closeTray}
              onDrop={dropTray}
            />
            <div className="flex-1 min-h-0 relative overflow-hidden [transform:translateZ(0)] [&_[aria-label='Close_the_page']]:hidden">
              {trayAt === "site" ? siteFor(trayWolt, trayAnswer, traySite || undefined) : pageView(true)}
              {!paging && trayAt !== "site" && (
                <div className="absolute inset-0 grid place-items-center px-8 text-center">
                  <div>
                    <div className="font-mono font-semibold text-acc">Nothing here yet</div>
                    <div className="mt-1 text-ui text-dim">
                      What {trayWolt || "this wolt"} shows you lands here: its site, and any page it sends in this chat.
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      {sheets}
      {mobPage && !twoPane && !thread && (
        <div className="fixed inset-0 z-page overflow-y-auto overscroll-contain bg-paper">{mobPage}</div>
      )}
      {!loading && !twoPane && (
        <LodgeMap
          overlay
          state={state}
          chats={chatsByWolt(roots, replies, state, seen)}
          onWolt={toWolt}
          onCard={chatOnMap}
          onGone={() => setMapChat(false)}
        />
      )}
      {mapChat && thread && (
        <div className="fixed z-sheet inset-x-0 bottom-0 h-[66vh] sm:inset-x-auto sm:right-3 sm:top-3 sm:bottom-3 sm:h-auto sm:w-[420px] flex rounded-t-2xl sm:rounded-2xl overflow-hidden bg-paper border border-line shadow-[0_-8px_30px_#30251833] animate-[fadein_.15s_ease-out]">
          <div className="flex-1 min-w-0 min-h-0 relative">{chatSheet()}</div>
        </div>
      )}
      <Menu
        open={menu}
        panel={menuSwipe.panel}
        scrim={menuSwipe.scrim}
        touch={menuSwipe.menu}
        close={() => setMenu(false)}
        title={state.title || "shell"}
        me={state.me}
        host={state.host}
        wolts={state.members.wolts}
        people={state.members.people}
        push={push}
        freshCount={freshCount}
        onThreads={() => setThread("")}
        onAgent={() => setAdding(true)}
        onEveryone={() => setThread("")}
        onSettings={state.lodge ? () => setLodgeSettings(true) : undefined}
        onShell={lodgeShell}
        nav={
          !twoPane
            ? {
                at: thread ? "" : mob,
                go: (to) => {
                  setMenu(false);
                  if (to === "map") {
                    openLodgeMap();
                    return;
                  }
                  if (to === "apps") {
                    setAppsOpen(true);
                    return;
                  }
                  if (to === "wolves") {
                    setWolves({});
                    return;
                  }
                  setThread("");
                  setMob(to);
                },
                waiting: chatsByWolt(roots, replies, state, seen).filter((c) => c.fresh && c.last.kind === "wolt")
                  .length,
                lodge: state.lodge,
              }
            : undefined
        }
        main={state.main}
        looks={state.looks}
        faces={state.faces}
        guestAgents={state.guest_agents}
      />
      {inviting && (
        <LinkModal
          title="Invite humans"
          sub="Anyone with this link comes in and picks a name"
          get={roomInvite}
          onClose={() => setInviting(false)}
        />
      )}
      {adding && <AddAgentSheet me={state.me} onClose={() => setAdding(false)} />}
      {loading && !naming && <Opening problem={error} />}
      {naming && <NameFirst done={() => setNaming(false)} />}
      {relayRoom && (relayKeyMissing || (link !== "open" && !(naming && link === "connecting"))) && (
        <Offline missing={relayKeyMissing} state={link} />
      )}
      {voiceUi}
      {who && (
        <Profile
          who={who}
          state={state}
          person={person}
          msgs={msgs}
          onPick={setWho}
          onClose={() => setWho("")}
          onSession={(wolt, name) => {
            setWho("");
            closeLodgeMap();
            void openSession(wolt, name);
          }}
          onMessage={(wolt) => {
            setWho("");
            closeLodgeMap();
            setMob("chats");
            toWolt(wolt);
          }}
          onNewChat={(wolt) => {
            setWho("");
            closeLodgeMap();
            setMob("chats");
            draftChat(wolt, true);
          }}
          onWolves={(wolt) => {
            setWho("");
            setWolves({ wolt });
          }}
          onOpen={(t) => {
            setWho("");
            closeLodgeMap();
            setThread(t);
          }}
        />
      )}
      {viewer}
      {!sheet && pageView(false)}
    </div>
  );
  // a page opened in a tab of its own (#page=ID): just the page, sealed as in the chat, its board saved to the room
  // the dock: a lodge phone on a wide screen
  if (!loading && wide && !pageTab)
    return (
      <div className="h-full">
        {!loading && (
          <Suspense fallback={null}>
            <Dock
              state={state}
              ctx={ctx}
              chats={deskChats}
              replies={replies}
              seen={seen}
              say={sayIn}
              composer={composerFor}
              onActive={setThread}
              markRead={mark}
              bridge={dockRef}
              overlays={
                <>
                  {sheets}
                  {voiceUi}
                  {viewer}
                </>
              }
              first={deskTabs.map((c) => c.id)}
              thread={thread}
              newChat={() => setStarting(true)}
              apps={() => setAppsOpen(true)}
              wolves={state.lodge ? () => setWolves({}) : undefined}
              settings={state.lodge ? () => setLodgeSettings(true) : undefined}
              shell={lodgeShell}
              push={push}
              toWolt={toWolt}
              openSession={(w, name) => void openSession(w, name)}
              newSession={(opts) => setNewSessionModal(opts)}
              hello={hello}
              newWith={(w) => draftChat(w, true)}
              draftHere={(w) => draftChat(w, false, true)}
              restoring={!!state.me && outboxFor !== state.me}
              lodgeBase={lodgeBase}
              termHere={termHere}
              lodgeLink={lodgeLink}
              site={(w, answer) => siteFor(w, answer)}
            />
          </Suspense>
        )}
      </div>
    );
  if (pageTab)
    return (
      <div className="h-full">
        {!loading && (
          <PageViewer tab id={pageTab} mark={state.pages?.[pageTab]} ctx={ctx} close={() => window.close()} />
        )}
      </div>
    );
  return room;
}
