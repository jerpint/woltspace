// Starting a chat: pick the wolt it is with (or go to the chat you already have with it), then say the first words.
import { IconButton } from "./ui/Button";
import { Sheet } from "./ui/Sheet";
import { useRef, useState } from "react";
import { SendHorizontal, X } from "lucide-react";
import { mix, woltColor, type Ctx, woltFace } from "./Message";
import type { Wolt } from "./room";

export function ToSheet({
  ctx,
  wolts,
  working,
  status,
  only,
  hasChat,
  onOpen,
  onStart,
  onClose,
}: {
  ctx: Ctx;
  wolts: Wolt[];
  working: Record<string, unknown>;
  status?: Record<string, { now?: string } | undefined>;
  only?: string;
  hasChat?: (wolt: string) => boolean;
  onOpen?: (wolt: string) => void;
  onStart: (text: string, agents: Record<string, boolean>, people: Record<string, boolean>, title: string) => void;
  onClose: () => void;
}) {
  const [to, setTo] = useState(only || ""),
    [q, setQ] = useState(""),
    [text, setText] = useState(""),
    [hi, setHi] = useState(0);
  // a group: you + several wolts in one chat (the first one picked leads: it answers whatever names nobody)
  const [group, setGroup] = useState(false),
    [many, setMany] = useState<string[]>([]);
  const msg = useRef<HTMLTextAreaElement>(null),
    find = useRef<HTMLInputElement>(null);
  const v = q.trim().toLowerCase();
  const busy = (w: string) => !!working[w];
  const list = wolts
    .filter((w) => !w.paused && (!v || w.wolt.toLowerCase().includes(v)))
    .sort(
      (a, b) =>
        (v ? +b.wolt.toLowerCase().startsWith(v) - +a.wolt.toLowerCase().startsWith(v) : 0) ||
        +busy(b.wolt) - +busy(a.wolt) ||
        a.wolt.localeCompare(b.wolt),
    );
  const pick = (w: string) => {
    if (group) {
      setMany((m) => (m.includes(w) ? m.filter((x) => x !== w) : [...m, w]));
      setQ("");
      setHi(0);
      return;
    }
    setTo(w);
    setQ("");
    setHi(0);
    setTimeout(() => msg.current?.focus(), 0);
  }; // a wolt you already chat with: a second chat, on a new session
  const unpick = () => {
    setTo("");
    setTimeout(() => find.current?.focus(), 0);
  };
  const start = () => {
    const t = text.trim();
    if (!t) return;
    if (group) {
      if (many.length >= 2) onStart(t, Object.fromEntries(many.map((w) => [w, true])), {}, "");
      return;
    }
    if (to) onStart(t, { [to]: true }, {}, "");
  };
  const ready = group ? many.length >= 2 : !!to;
  const mark = (n: string) => {
    const i = v ? n.toLowerCase().indexOf(v) : -1;
    return i < 0 ? (
      n
    ) : (
      <>
        {n.slice(0, i)}
        <b className="text-acc">{n.slice(i, i + v.length)}</b>
        {n.slice(i + v.length)}
      </>
    );
  };
  const row = (w: Wolt, i: number) => {
    const now = status?.[w.wolt]?.now;
    return (
      <button
        key={w.wolt}
        type="button"
        onClick={() => pick(w.wolt)}
        onPointerDown={(e) => e.preventDefault()}
        className={`w-full flex items-center gap-2.5 px-4 py-2 border-0 border-t border-line text-left cursor-pointer ${v && i === hi ? "bg-highlight" : "bg-transparent"}`}
      >
        <img src={woltFace(w.wolt, w.creature)} alt="" className="pixel w-[34px] h-[34px] flex-none" />
        <span className="flex-1 min-w-0">
          <span
            className="block truncate font-mono font-semibold text-sm"
            style={{ color: woltColor(w.wolt, ctx.wolts) }}
          >
            {mark(w.wolt)}
          </span>
          <small className="block truncate text-xs text-dim">
            {busy(w.wolt) ? "working" + (now ? " · " + now : "") : now || "resting"}
            {group ? "" : hasChat?.(w.wolt) ? " · another chat, new session" : " · new chat"}
          </small>
        </span>
        {busy(w.wolt) && <i className="flex-none w-2 h-2 rounded-full bg-online" />}
        {group && (
          <span
            className={`flex-none w-6 h-6 rounded-full border-2 grid place-items-center text-ui ${many.includes(w.wolt) ? "border-acc bg-acc text-white" : "border-line"}`}
          >
            {many.includes(w.wolt) ? "✓" : ""}
          </span>
        )}
      </button>
    );
  };
  const busyOnes = list.filter((w) => busy(w.wolt)),
    rest = list.filter((w) => !busy(w.wolt));
  const sec = "px-4 pt-3 pb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim";
  const toWolt = wolts.find((w) => w.wolt === to);
  return (
    <Sheet label="New message" onClose={onClose} z="var(--z-index-sheet)" size="tall" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-[5px] rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">{group ? "NEW GROUP" : "NEW MESSAGE"}</b>
              {!only && (
                <button
                  type="button"
                  onClick={() => {
                    setGroup((g) => !g);
                    setMany(to ? [to] : []);
                    setTo("");
                  }}
                  className={`h-8 px-3 mr-1 rounded-full border font-mono text-small cursor-pointer ${group ? "border-acc bg-acc text-white" : "border-line bg-white text-dim"}`}
                >
                  {group ? "Group ✓" : "＋ Group"}
                </button>
              )}
              <IconButton press="none" label="Cancel" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <label className="flex-none flex items-center gap-2 mx-4 mt-1 px-3 py-1.5 min-h-[44px] rounded-xl border border-line bg-white">
            <span className="text-dim text-sm">To:</span>
            {group &&
              many.map((w, i) => {
                const x = wolts.find((y) => y.wolt === w);
                return (
                  <span
                    key={w}
                    className="inline-flex items-center gap-1 rounded-full bg-person-chip pl-0.5 pr-1 py-0.5"
                  >
                    <img src={woltFace(w, x?.creature)} alt="" className="pixel w-6 h-6" />
                    <b className="font-mono text-ui" style={{ color: woltColor(w, ctx.wolts) }}>
                      {w}
                    </b>
                    {i === 0 && <small className="text-dim text-tag">leads</small>}
                    <button
                      type="button"
                      aria-label={`Not ${w}`}
                      onClick={() => pick(w)}
                      className="w-6 h-6 grid place-items-center border-0 bg-transparent text-dim cursor-pointer"
                    >
                      <X size={13} />
                    </button>
                  </span>
                );
              })}
            {!group && toWolt ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-person-chip pl-0.5 pr-1 py-0.5">
                <img src={woltFace(toWolt.wolt, toWolt.creature)} alt="" className="pixel w-6 h-6" />
                <b className="font-mono text-ui" style={{ color: woltColor(toWolt.wolt, ctx.wolts) }}>
                  {toWolt.wolt}
                </b>
                <button
                  type="button"
                  aria-label={`Not ${toWolt.wolt}`}
                  onClick={unpick}
                  className="w-6 h-6 grid place-items-center border-0 bg-transparent text-dim cursor-pointer"
                >
                  <X size={13} />
                </button>
              </span>
            ) : (
              <input
                ref={find}
                autoFocus={!only}
                value={q}
                placeholder="type a wolt…"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                onChange={(e) => {
                  setQ(e.target.value);
                  setHi(0);
                }}
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                    e.preventDefault();
                    setHi((h) => (h + (e.key === "ArrowDown" ? 1 : -1) + list.length) % Math.max(1, list.length));
                  }
                  if ((e.key === "Enter" || e.key === "Tab") && v && list[hi]) {
                    e.preventDefault();
                    pick(list[hi].wolt);
                  }
                }}
                className="flex-1 min-w-0 border-0 outline-none bg-transparent font-mono text-sm py-1"
              />
            )}
          </label>
          {!group && to ? (
            <div className="flex-1 min-h-0" onClick={() => msg.current?.focus()}>
              {hasChat?.(to) && onOpen && (
                <p className="mx-4 mt-3 text-ui leading-snug text-dim">
                  You already chat with {to}. What you write here starts another chat, on a new session.{" "}
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpen(to);
                    }}
                    className="border-0 bg-transparent p-0 font-semibold text-acc underline cursor-pointer"
                  >
                    Open the chat you have
                  </button>
                </p>
              )}
            </div>
          ) : (
            <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain mt-1">
              {v ? (
                list.map(row)
              ) : (
                <>
                  {busyOnes.length > 0 && <div className={sec}>Working now</div>}
                  {busyOnes.map(row)}
                  <div className={sec}>{busyOnes.length ? "Everyone else" : "Your wolts"}</div>
                  {rest.map(row)}
                </>
              )}
              {!list.length && <p className="px-4 py-6 text-center text-sm text-dim">No wolt called “{q.trim()}”</p>}
            </div>
          )}
          <div className="flex-none flex items-end gap-2 px-4 pt-2 pb-[max(14px,env(safe-area-inset-bottom))] border-t border-line">
            <textarea
              ref={msg}
              autoFocus={!!only}
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={2}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && !("ontouchstart" in window)) {
                  e.preventDefault();
                  start();
                }
              }}
              placeholder={
                group
                  ? many.length >= 2
                    ? `Message ${many.join(", ")}…`
                    : "Pick 2 or more wolts, then write…"
                  : to
                    ? `Message ${to}…`
                    : "Pick a wolt above, then write…"
              }
              className="flex-1 min-w-0 rounded-2xl border-2 px-3 py-2 text-reading leading-snug resize-none outline-none"
              style={{
                background: mix(ctx.person(ctx.me).color, "#ffffff", 0.82),
                borderColor: mix(ctx.person(ctx.me).color, "#ffffff", 0.5),
              }}
            />
            <button
              type="button"
              aria-label="Send: starts the chat"
              onClick={start}
              disabled={!text.trim() || !ready}
              onPointerDown={(e) => e.preventDefault()}
              onMouseDown={(e) => e.preventDefault()}
              className="flex-none w-[46px] h-[46px] rounded-full bg-acc grid place-items-center border-0 cursor-pointer disabled:opacity-40 disabled:cursor-default"
            >
              <SendHorizontal size={22} className="text-white" />
            </button>
          </div>
        </>
      )}
    </Sheet>
  );
}
