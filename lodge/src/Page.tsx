// A page an agent posted: a still tile in the chat (nothing runs there), and full screen when opened, like a photo.
// Opened, it runs in a sealed frame: its own empty origin, no storage, no way out to the internet (pages.js puts the
// policy first in it). It reaches the room through one door only: it hands the app changes to its board, and the app
// hands it back the changes the room confirmed, in order, each stamped by the room with who made it.
import { IconButton } from "./ui/Button";
import { SealedFrame } from "./Sealed";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { ExternalLink, FileCode2, X } from "lucide-react";
import type { Msg, PageRef } from "./room";
import { changeGate, linkOf, look, sealed, type Open } from "./pages.js";
import type { Ctx } from "./Message";

// A link tapped inside a page: you see where it goes, and only your tap on Open opens it (a real tap, so it's a new tab)
export function LinkAsk({ url, close }: { url: string; close: () => void }) {
  const u = new URL(url);
  return (
    <div className="fixed inset-0 z-viewer flex items-end justify-center" onClick={close}>
      <div className="absolute inset-0 bg-scrim-light animate-[fadein_.12s_ease-out]" />
      <div
        role="dialog"
        aria-label="Open this link?"
        onClick={(e) => e.stopPropagation()}
        className="relative w-full max-w-[480px] m-2 mb-[max(8px,env(safe-area-inset-bottom))] rounded-2xl bg-paper border border-line p-4 shadow-lift animate-[rise_.18s_cubic-bezier(.2,.8,.2,1)]"
      >
        <div className="text-ui text-dim">The page wants to open</div>
        <div className="mt-0.5 text-title font-semibold break-all">{u.hostname}</div>
        <div className="mt-0.5 font-mono text-small text-dim break-all line-clamp-3">{u.href}</div>
        <div className="flex gap-2 mt-3.5">
          <button
            type="button"
            onClick={close}
            className="flex-1 h-11 rounded-xl border border-line bg-white text-reading font-semibold cursor-pointer"
          >
            Cancel
          </button>
          <a
            href={u.href}
            target="_blank"
            rel="noopener noreferrer"
            onClick={close}
            className="flex-1 h-11 rounded-xl bg-acc text-white text-reading font-semibold grid place-items-center no-underline"
          >
            Open ↗
          </a>
        </div>
      </div>
    </div>
  );
}

export function PageTile({ m, ctx }: { m: Msg; ctx: Ctx }) {
  const p = m.page!;
  return (
    <button
      type="button"
      data-tap
      onClick={() => ctx.openPage?.(p.id)}
      className="mt-1 mb-0.5 flex w-[min(260px,68vw)] items-center gap-2.5 rounded-xl border border-line bg-paper px-3 py-2.5 text-left cursor-pointer"
    >
      <span className="grid h-10 w-10 flex-none place-items-center rounded-lg bg-acc-soft">
        <FileCode2 size={20} className="text-acc" />
      </span>
      <span className="min-w-0 flex-1">
        <b className="block truncate text-reading">{p.title || "Page"}</b>
        {p.line && <span className="block truncate text-ui text-dim">{p.line}</span>}
        <span className="block font-mono text-label text-dim">page · v{p.v}</span>
      </span>
      <span className="flex-none rounded-lg border border-acc px-2 py-0.5 font-mono text-meta font-semibold text-acc">
        Open
      </span>
    </button>
  );
}

// mark: where the room says this page stands ({v, n} from /api/state); when it moves, the viewer asks for what's new
export function PageViewer({
  id,
  mark,
  ctx,
  close,
  tab,
  docked,
  bare,
}: {
  id: string;
  mark?: { v: number; n: number };
  ctx: Ctx;
  close: () => void;
  tab?: boolean;
  docked?: boolean;
  bare?: boolean;
}) {
  // bare: only the page, edge to edge: what holds it already says its name (a tab), so no title bar and no frame within a frame
  // docked: beside the chat on a wide screen, filling the pane it's put in
  // tab: the page alone in a browser tab of its own
  const frame = useRef<HTMLIFrameElement>(null);
  const [page, setPage] = useState<{ title?: string; by?: string; v: number; html: string } | null>(null);
  const [trouble, setTrouble] = useState<"" | "missing" | "unreachable">("");
  const [ask, setAsk] = useState(""); // a link the page asked to open
  const cur = useRef<Open>({ v: 0, changes: [] }),
    ready = useRef(false),
    busy = useRef(false),
    again = useRef(false),
    retry = useRef(0);
  const open = useRef(true); // closed: a load still on its way is dropped, and nothing tries again
  const tell = (msg: object) => frame.current?.contentWindow?.postMessage({ shellphone: 1, ...msg }, "*"); // a sealed frame has no origin to name

  const load = async () => {
    if (!open.current) return;
    if (busy.current) {
      again.current = true;
      return;
    }
    busy.current = true;
    clearTimeout(retry.current);
    const r = await look(cur.current, (after, v) =>
      open.current && ctx.pages ? ctx.pages.get(id, after, v) : Promise.resolve(null),
    );
    if (!open.current) return;
    if (r.error) {
      setTrouble(r.error);
      // couldn't reach the room: what's shown stays, and it tries again by itself (the room's state may not move meanwhile)
      if (r.error === "unreachable") retry.current = window.setTimeout(load, 3000);
    } else if (r.page) {
      // a new version, with its whole board: the frame starts over and gets the board once it says it's ready
      cur.current = r.page;
      ready.current = false;
      setTrouble("");
      setPage({ title: r.page.title, by: r.page.by, v: r.page.v, html: sealed(r.page.html || "") });
    } else if (r.fresh) {
      setTrouble("");
      if (r.fresh.length) {
        cur.current = { ...cur.current, changes: [...cur.current.changes, ...r.fresh] };
        if (ready.current) tell({ type: "changes", changes: r.fresh });
      }
    }
    busy.current = false;
    if (again.current) {
      again.current = false;
      load();
    }
  };
  useEffect(
    () => () => {
      open.current = false;
      clearTimeout(retry.current);
    },
    [],
  );
  useEffect(() => {
    load();
  }, [id, mark?.v, mark?.n]);

  useEffect(() => {
    const acceptChange = changeGate(id);
    const hear = async (e: MessageEvent) => {
      const d = e.data;
      if (!frame.current || e.source !== frame.current.contentWindow || !d || d.shellphone !== 1) return; // only this page's frame
      const link = linkOf(d);
      if (link) {
        setAsk(link);
        return;
      }
      if (d.type === "ready") {
        ready.current = true;
        const me = ctx.person(ctx.me);
        tell({ type: "init", me: { name: me.name, color: me.color }, changes: cur.current.changes }); // its board, and nothing else of the room
      } else if (d.type === "change" && d.op !== undefined) {
        const body = acceptChange(d.op);
        if (body === null) return; // malformed, oversized, or too frequent
        await ctx.pages?.change(body);
        load(); // the room's copy comes back stamped, and only then does the page draw it
      }
    };
    addEventListener("message", hear);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    addEventListener("keydown", key);
    return () => {
      removeEventListener("message", hear);
      removeEventListener("keydown", key);
    };
  }, [id]);

  // the handle and the title bar pull down to close, like a photo
  const from = useRef<number | null>(null),
    [dy, setDy] = useState(0);
  const pull = {
    onTouchStart: (e: React.TouchEvent) => {
      from.current = e.touches[0].clientY;
    },
    onTouchMove: (e: React.TouchEvent) => {
      if (from.current !== null) setDy(Math.max(0, e.touches[0].clientY - from.current));
    },
    onTouchEnd: () => {
      from.current = null;
      if (dy > 90) close();
      else setDy(0);
    },
  };
  // on a computer screen: a window over the chat, the chat faded behind it (a click outside closes it); on a phone, the whole screen
  const wide = !tab && !docked && typeof window !== "undefined" && window.matchMedia("(min-width: 900px)").matches;
  const sheet = (
    <div
      className={
        wide
          ? "relative z-[1] flex flex-col bg-paper w-[min(1100px,92vw)] h-[88vh] rounded-2xl overflow-hidden shadow-dialog animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)]"
          : "fixed inset-0 z-dialog flex flex-col bg-paper"
      }
      role="dialog"
      aria-label={page?.title || "Page"}
      style={
        wide
          ? undefined
          : {
              transform: dy ? `translateY(${dy}px)` : undefined,
              transition: from.current === null ? "transform .2s" : "none",
            }
      }
    >
      {!bare && (
        <div
          {...(wide || tab || docked ? {} : pull)}
          className="flex-none touch-none border-b border-line bg-panel pt-[env(safe-area-inset-top)]"
        >
          {wide || tab || docked ? (
            <div className="h-2" />
          ) : (
            <div className="mx-auto mt-2 h-[5px] w-10 rounded-full bg-line" />
          )}
          <div className="flex items-center gap-2 px-4 pb-2 pt-1">
            <div className="min-w-0 flex-1">
              <div className="truncate text-base font-semibold">
                {page?.title || (trouble === "missing" ? "This page is gone" : "Opening…")}
              </div>
              <div className="truncate font-mono text-meta text-dim">
                {page
                  ? `by ${page.by || "an agent"} · v${page.v}${wide || tab || docked ? "" : " · swipe down for the chat"}`
                  : " "}
              </div>
            </div>
            {!tab && (
              <a
                href={`${location.pathname}#page=${encodeURIComponent(id)}`}
                target="_blank"
                rel="noopener"
                title="Open in a new tab"
                aria-label="Open in a new tab"
                className="grid h-10 w-10 flex-none place-items-center text-dim hover:text-ink"
              >
                <ExternalLink size={19} />
              </a>
            )}
            {!tab && (
              <IconButton press="none" label="Close the page" size="lg" onClick={close} icon={<X size={22} />} />
            )}
          </div>
        </div>
      )}
      {page ? (
        <SealedFrame
          ref={frame}
          key={page.v}
          title={page.title || "Page"}
          html={page.html}
          className={
            bare ? "min-h-0 flex-1 border-0 bg-white" : "m-2.5 min-h-0 flex-1 rounded-xl border border-line bg-white"
          }
        />
      ) : (
        <div className="flex-1 grid place-items-center font-mono text-sm text-dim">
          {trouble === "missing"
            ? "The room doesn't have this page anymore."
            : trouble
              ? "Can't reach the room, trying again…"
              : "…"}
        </div>
      )}
      {page && trouble === "unreachable" && (
        <div className="flex-none text-center font-mono text-meta text-acc">Can't reach the room, trying again…</div>
      )}
      <div
        data-seal-note
        className="flex-none px-4 pb-[max(10px,env(safe-area-inset-bottom))] text-center font-mono text-label text-dim"
      >
        🔒 Sealed: it can only save this board. It can't read the chat, your phone or the internet.
      </div>
    </div>
  );
  const asking = ask ? <LinkAsk url={ask} close={() => setAsk("")} /> : null;
  if (!wide)
    return (
      <>
        {sheet}
        {asking}
      </>
    );
  return (
    <div className="fixed inset-0 z-dialog grid place-items-center">
      <div
        onClick={close}
        className="absolute inset-0 bg-scrim-deep backdrop-blur-[3px] animate-[fadein_.18s_ease-out]"
      />
      {sheet}
      {asking}
    </div>
  );
}

export type { PageRef };

// GUIDE TESTBED: a page plays right in the chat, like a slide, full width of its bubble and live (it can be tapped).
// No scaling: the page gets the real size, portrait on a phone and 16:9 on a wide screen, and lays itself out for
// either (the guide's kit does that). ⤢ opens it full screen.
// Inside a held message's lifted copy: draw pages as a still frame, so holding never starts a second live copy
export const Still = createContext(false);

export function PageInline({ m, ctx }: { m: Msg; ctx: Ctx }) {
  // Live only near the screen: a long chat of pages runs just the few in view, the rest wait as a still frame.
  const p = m.page!;
  const box = useRef<HTMLDivElement>(null),
    got = useRef("");
  const still = useContext(Still);
  const [near, setNear] = useState(false);
  const [html, setHtml] = useState("");
  const [failed, setFailed] = useState(false); // never "drawing…" forever: say so, and the full-screen view can still try
  const [talky, setTalky] = useState(false);
  const [ask, setAsk] = useState("");
  const frame = useRef<HTMLIFrameElement>(null); // a page with a board it shares with the room plays full screen, where that works
  useEffect(() => {
    const el = box.current;
    if (still) return;
    if (!el || typeof IntersectionObserver === "undefined") {
      setNear(true);
      return;
    }
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "600px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, [still]);
  useEffect(() => {
    const key = `${p.id}:${p.v}`;
    if (!near || got.current === key) return;
    let live = true;
    setFailed(false);
    look({ v: 0, changes: [] }, (after, v) => (ctx.pages ? ctx.pages.get(p.id, after, v) : Promise.resolve(null)))
      .then((r) => {
        if (!live) return;
        if (r.page) {
          got.current = key;
          setHtml(sealed(r.page.html || "", true));
        } else setFailed(true);
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, [p.id, p.v, near]);
  useEffect(() => {
    if (still) return;
    const hear = (e: MessageEvent) => {
      const d = e.data;
      if (!frame.current || e.source !== frame.current.contentWindow || !d || d.shellphone !== 1) return;
      if (d.type === "board") setTalky(true);
      const link = linkOf(d);
      if (link) setAsk(link);
    };
    addEventListener("message", hear);
    return () => removeEventListener("message", hear);
  }, [still]);
  const open = (e: { stopPropagation: () => void }) => {
    e.stopPropagation();
    ctx.openPage?.(p.id);
  };
  if (talky) return <PageTile m={m} ctx={ctx} />;
  return (
    <div ref={box} className="mt-1.5 mb-0.5 w-full">
      <div className="relative w-full overflow-hidden rounded-xl border border-line bg-white shadow-raise aspect-[4/5] sm:aspect-video">
        {html && near && !still ? (
          <SealedFrame ref={frame} title={p.title} html={html} className="absolute inset-0 h-full w-full border-0" />
        ) : failed ? (
          <div className="absolute inset-0 grid place-items-center font-mono text-xs text-dim">
            couldn't load this page here: ⤢ to open it
          </div>
        ) : (
          <div
            className={`absolute inset-0 grid place-items-center font-mono text-xs text-dim ${near ? "animate-pulse" : ""}`}
          >
            {near ? "drawing…" : p.title}
          </div>
        )}
        <button
          type="button"
          data-tap
          onClick={open}
          aria-label="Full screen"
          className="absolute right-2 top-2 grid h-8 w-8 place-items-center rounded-lg border border-line bg-paper/90 text-ink cursor-pointer text-base shadow-sm"
        >
          ⤢
        </button>
      </div>
      {/* outside the frame, so holding it reaches the message (react, reply) even when the page has no text above it */}
      <div className="mt-1 flex items-center gap-1.5 font-mono text-meta text-dim">
        <FileCode2 className="h-3 w-3 flex-none" aria-hidden="true" />
        <span className="min-w-0 truncate">{p.title}</span>
        <button
          type="button"
          data-tap
          onClick={open}
          className="ml-auto flex-none border-0 bg-transparent p-0 font-mono text-meta text-dim cursor-pointer underline-offset-2 hover:underline"
        >
          open ⤢
        </button>
      </div>
      {ask && <LinkAsk url={ask} close={() => setAsk("")} />}
    </div>
  );
}
