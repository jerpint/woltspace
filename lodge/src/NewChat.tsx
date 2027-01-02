// Starting a chat: pick the wolt (or 2 to 8 wolts for a group), then talk, attach or write in the one shared Composer.
import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { Composer, clearDraft } from "./Composer";
import { woltColor, type Ctx, woltFace, voiceInk } from "./Message";
import type { ChatTarget, Wolt } from "./room";
import { IconButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Sheet } from "./ui/Sheet";

export const NEW_CHAT_DRAFT = "__new_chat__";
const GROUP_MAX = 8;

export function ToSheet({
  ctx,
  wolts,
  working,
  status,
  only,
  ask,
  hasChat,
  onOpen,
  onStart,
  onFiles,
  onMic,
  onTargetChange,
  onClose,
}: {
  ctx: Ctx;
  wolts: Wolt[];
  working: Record<string, unknown>;
  status?: Record<string, { now?: string } | undefined>;
  only?: string;
  ask?: boolean; // Ask a wolt (askWolt.ts): the request is already written, to one wolt of your choice
  hasChat?: (wolt: string) => boolean;
  onOpen?: (wolt: string) => void;
  onStart: (text: string, agents: Record<string, boolean>, people: Record<string, boolean>, title: string) => void;
  onFiles: (files: File[], text: string, target: ChatTarget) => void;
  onMic: (target: ChatTarget) => void;
  onTargetChange?: () => void;
  onClose: () => void;
}) {
  const [to, setTo] = useState(only || ""),
    [q, setQ] = useState(""),
    [hi, setHi] = useState(0),
    [needTarget, setNeedTarget] = useState("");
  // a group: you + several wolts in one chat (the first one picked leads: it answers whatever names nobody)
  const [group, setGroup] = useState(false),
    [many, setMany] = useState<string[]>([]);
  const msg = useRef<HTMLTextAreaElement>(null),
    find = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (only) msg.current?.focus();
  }, [only]);
  useEffect(() => () => clearDraft(NEW_CHAT_DRAFT), []);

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
    setNeedTarget("");
    if (group) {
      if (!many.includes(w) && many.length >= GROUP_MAX) {
        setNeedTarget(`At most ${GROUP_MAX} wolts in a group.`);
        return;
      }
      onTargetChange?.();
      setMany((m) => (m.includes(w) ? m.filter((x) => x !== w) : [...m, w]));
      setQ("");
      setHi(0);
      return;
    }
    onTargetChange?.();
    setTo(w);
    setQ("");
    setHi(0);
    setTimeout(() => msg.current?.focus(), 0);
  }; // a wolt you already chat with: a second chat, on a new session
  const unpick = () => {
    onTargetChange?.();
    setTo("");
    setNeedTarget("");
    setTimeout(() => find.current?.focus(), 0);
  };
  const ready = group ? many.length >= 2 && many.length <= GROUP_MAX : !!to;
  const target = (): ChatTarget => (group ? { group: many } : { wolt: to });
  const askForTarget = () => {
    setNeedTarget(
      group
        ? many.length === 1
          ? "Pick at least one more wolt above."
          : "Pick 2 or more wolts above first."
        : "Pick a wolt above first.",
    );
    find.current?.focus();
  };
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
            style={{ color: voiceInk(woltColor(w.wolt, ctx.wolts)) }}
          >
            {mark(w.display_name || w.wolt)}
          </span>
          <small className="block truncate text-xs text-dim">
            {busy(w.wolt) ? `working${now ? ` · ${now}` : ""}` : now || "resting"}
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
  const tagWolts = group ? wolts.filter((w) => many.includes(w.wolt)) : toWolt ? [toWolt] : [];
  return (
    <Sheet label={ask ? "Ask a wolt" : "New message"} onClose={onClose} z="var(--z-index-sheet)" size="tall" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-[5px] rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">
                {ask ? "ASK A WOLT" : group ? "NEW GROUP" : "NEW MESSAGE"}
              </b>
              {!only && !ask && (
                <span className="mr-1">
                  <Pill
                    size="sm"
                    on={group}
                    onClick={() => {
                      onTargetChange?.();
                      setNeedTarget("");
                      setGroup((g) => !g);
                      setMany(to ? [to] : []);
                      setTo("");
                    }}
                  >
                    {group ? "Group ✓" : "+ Group"}
                  </Pill>
                </span>
              )}
              <IconButton press="none" label="Cancel" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <label
            className={`flex-none flex flex-wrap items-center gap-1.5 mx-4 mt-1 px-3 py-1.5 min-h-[44px] rounded-xl border bg-surface ${needTarget ? "border-acc" : "border-line"}`}
          >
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
                    <b className="font-mono text-ui" style={{ color: voiceInk(woltColor(w, ctx.wolts)) }}>
                      {x?.display_name || w}
                    </b>
                    {i === 0 && <small className="text-dim text-tag">leads</small>}
                    <IconButton
                      size="xs"
                      tone="plain"
                      press="none"
                      label={`Not ${x?.display_name || w}`}
                      icon={<X size={13} />}
                      onClick={() => pick(w)}
                    />
                  </span>
                );
              })}
            {!group && toWolt ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-person-chip pl-0.5 pr-1 py-0.5">
                <img src={woltFace(toWolt.wolt, toWolt.creature)} alt="" className="pixel w-6 h-6" />
                <b className="font-mono text-ui" style={{ color: voiceInk(woltColor(toWolt.wolt, ctx.wolts)) }}>
                  {toWolt.display_name || toWolt.wolt}
                </b>
                <IconButton
                  size="xs"
                  tone="plain"
                  press="none"
                  label={`Not ${toWolt.display_name || toWolt.wolt}`}
                  icon={<X size={13} />}
                  onClick={unpick}
                />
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
                  if (needTarget) setNeedTarget("");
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
                className="flex-1 min-w-24 border-0 outline-none bg-transparent font-mono text-sm py-1"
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
          {needTarget && (
            <div
              role="status"
              className="flex-none px-4 py-1.5 bg-acc-soft border-t border-acc font-mono text-xs text-acc"
            >
              {needTarget}
            </div>
          )}
          <Composer
            draft={NEW_CHAT_DRAFT}
            inputRef={msg}
            wolts={tagWolts}
            people={ctx.people}
            working={working}
            me={ctx.me}
            canSend={ready}
            onNeedTarget={askForTarget}
            onText={(t) => {
              if (group) onStart(t, Object.fromEntries(many.map((w) => [w, true])), {}, "");
              else if (to) onStart(t, { [to]: true }, {}, "");
            }}
            onFiles={(f, t) => onFiles(f, t, target())}
            onMic={() => onMic(target())}
            placeholder={
              group
                ? many.length >= 2
                  ? `Message ${many.join(", ")}…`
                  : many.length === 1
                    ? "Pick one more wolt above…"
                    : "Pick 2 or more wolts above…"
                : to
                  ? `Message ${to}…`
                  : "Pick a wolt above…"
            }
          />
        </>
      )}
    </Sheet>
  );
}
