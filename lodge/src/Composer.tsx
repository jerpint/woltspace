// Shell's composer: a big round mic while the box is empty, the send arrow once you type or attach. A paperclip for files, or paste them:
// they wait above the box until you send, like iMessage.
// Typing @ suggests the room's wolts; typing / at the start offers a few ready-made asks.
import { woltFace } from "./Message";
import { GentleButton } from "./GentleButton";
import { IconButton } from "./ui/Button";
import { useEffect, useId, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import {
  File as FileIcon,
  Mic,
  Paperclip,
  Pause,
  SendHorizontal,
  X,
  Zap,
  Plus,
  MessagesSquare,
  LayoutGrid,
  SquareTerminal,
  CircleHelp,
  Square,
  Globe,
} from "lucide-react";
import { relayRoom } from "./relay";
import { QuoteBoxes, ReplyToSelection, useFoldedAnswer } from "./QuoteReply";
import { clearQuotes, useQuotes } from "./quoteStore";
import { composeQuoted, hasAnswer } from "./quotes.js";
import type { Person, Wolt } from "./room";
import { personAvatar, woltAvatar } from "./sprites";
import { worn } from "./hats";
import { handle as handleOf, mentionNames } from "./mentions.js";
import {
  groupLodgeCommands,
  lodgeCommands,
  matchingLodgeCommands,
  type LodgeCommand,
  type LodgeCommandAction,
} from "./lodgeCommands";

// What you were typing, kept per box (the main chat, each thread) while you go back and forth.
const drafts = new Map<string, string>();
const attached = new Map<string, { f: File; url?: string }[]>(); // and the files waiting with it
const MOST = 10; // files in one message (the room takes no more)

export function clearDraft(key: string) {
  for (const x of attached.get(key) || []) if (x.url) URL.revokeObjectURL(x.url);
  attached.delete(key);
  drafts.delete(key);
}

export function moveDraft(from: string, to: string) {
  if (!from || !to || from === to) return;
  const t = drafts.get(from);
  if (t && !drafts.has(to)) drafts.set(to, t);
  drafts.delete(from);
  const f = attached.get(from);
  if (f?.length && !attached.has(to)) attached.set(to, f);
  attached.delete(from);
}

export function Composer({
  draft,
  wolts,
  people = [],
  working = {},
  host,
  me,
  onText,
  onFiles,
  onMic,
  placeholder,
  lodgeCommandsAllowed,
  onLodgeCommand,
  groupCommands,
  actions,
  terminalAvailable,
  canSend = true,
  onNeedTarget,
  inputRef,
  quoteFrom = "",
}: {
  draft: string;
  wolts: Wolt[];
  people?: Person[];
  working?: Record<string, unknown>;
  host?: string;
  me: string;
  onText: (t: string) => void;
  onFiles: (f: File[], text: string) => void;
  onMic: () => void;
  placeholder?: string;
  lodgeCommandsAllowed?: boolean; // the lodge's shortcuts are run in this chat
  groupCommands?: boolean; // a group chat: the shortcuts that fit several wolts, in place of one wolt's
  onLodgeCommand?: (action: Exclude<LodgeCommandAction, "help">) => void;
  terminalAvailable?: boolean;
  actions?: boolean; // a lodge phone: the ⚡ button, everything you can do with this chat's wolt
  canSend?: boolean;
  onNeedTarget?: () => void;
  inputRef?: React.RefObject<HTMLTextAreaElement | null>;
  quoteFrom?: string; // the chat whose messages can be quoted into this box
}) {
  const quotes = useQuotes(quoteFrom);
  const root = useRef<HTMLDivElement>(null);
  // to a quote's own field once it is drawn; to the message box when there is none (a single quote is answered there)
  const goTo = (id?: string) =>
    requestAnimationFrame(() =>
      (root.current?.querySelector<HTMLTextAreaElement>(`[data-answer="${id}"]`) || box.current)?.focus(),
    );
  const prevDraft = useRef(draft);
  if (prevDraft.current !== draft) {
    moveDraft(prevDraft.current, draft);
    prevDraft.current = draft;
  }
  const [text, setTextNow] = useState(() => drafts.get(draft) || "");
  const [slashDismissed, setSlashDismissed] = useState(false);
  const [slashOpen, setSlashOpen] = useState(false);
  const [slashCursor, setSlashCursor] = useState(-1);
  const [commandHelp, setCommandHelp] = useState(false);
  const commandTaken = useRef(false);
  const slashId = useId(),
    reduced = useReducedMotion();
  const setText = (t: string) => {
    setTextNow(t);
    if (t) drafts.set(draft, t);
    else drafts.delete(draft);
  };
  useFoldedAnswer(quoteFrom, quotes, text, (t) => {
    setText(t);
    requestAnimationFrame(grow);
  });
  const box = useRef<HTMLTextAreaElement>(null),
    pick = useRef<HTMLInputElement>(null);
  const [files, setFilesNow] = useState(() => attached.get(draft) || []); // attached, not sent yet
  const setFiles = (f: { f: File; url?: string }[]) => {
    setFilesNow(f);
    if (f.length) attached.set(draft, f);
    else attached.delete(draft);
  };
  const [full, setFull] = useState(false);
  // A room through the relay carries text only, for now. Its paperclip opens what's coming instead, and the relay counts
  // the taps (only which one: the paperclip, voice or files; no room, no name, no words) so we know what people want.
  const [soon, setSoon] = useState(false);
  const tap = (what: "more" | "mic" | "file") =>
    fetch(`/tap?what=${what}`, {
      method: "POST",
      keepalive: true,
      referrerPolicy: "no-referrer",
      credentials: "omit",
    }).catch(() => {});
  const comingSoon = () => {
    if (!soon) tap("more");
    setSoon(!soon);
  };
  const attach = (f: File[]) => {
    const room = MOST - files.length,
      took = f.slice(0, Math.max(0, room));
    if (took.length < f.length) {
      setFull(true);
      setTimeout(() => setFull(false), 3000);
    }
    if (took.length) {
      setSlashOpen(false);
      setSlashDismissed(true);
      setCommandHelp(false);
    }
    setFiles([
      ...files,
      ...took.map((x) => ({ f: x, url: x.type.startsWith("image/") ? URL.createObjectURL(x) : undefined })),
    ]);
    box.current?.focus();
  };
  const unattach = (i: number) => {
    if (files[i].url) URL.revokeObjectURL(files[i].url!);
    setFiles(files.filter((_, j) => j !== i));
  };
  const tag = text.match(/(?:^|\s)@([\w-]*)$/);
  const handle = (p: Person) => handleOf(p.name); // what @ inserts for a human (mentions.js)
  const tagOpts = tag ? wolts.filter((w) => w.wolt.toLowerCase().startsWith(tag[1].toLowerCase())) : [];
  const tagPeople = tag
    ? people.filter((p) => handle(p) && handle(p).toLowerCase().startsWith(tag[1].toLowerCase()))
    : [];
  const mirror = useRef<HTMLDivElement>(null);
  const known = mentionNames(wolts, people);
  const keep = (e: React.MouseEvent) => e.preventDefault(); // tapping a name keeps the keyboard up, so the list does not jump away under the finger
  const owner = (email: string) => people.find((p) => p.email === email);
  // a paused agent is off: it stays in the @ list, greyed, and a tag for it says so above the box (only the room's host
  // or its keeper brings it back, from the menu)
  const deaf = wolts
    .filter((w) => w.paused && new RegExp(`(?:^|\\s)@${w.wolt.replace(/[-]/g, "\\-")}(?![\\w-])`, "i").test(text))
    .map((w) => w.wolt);
  const canBrowseCommands = !!lodgeCommandsAllowed && !!onLodgeCommand && files.length === 0;
  const showSlashButton = false;
  const commandList = groupCommands ? groupLodgeCommands : lodgeCommands;
  const typedSlash = matchingLodgeCommands(text, commandList);
  const lodgeSlash =
    canBrowseCommands && (slashOpen || (!slashDismissed && typedSlash !== null))
      ? ((typedSlash ?? matchingLodgeCommands("/", commandList))?.filter(
          (s) => s.tag !== "terminal" || terminalAvailable,
        ) ?? [])
      : null;

  // grow only when the words need another line, and shrink back when the box empties: no size change on each key
  const grow = () => {
    const b = box.current;
    if (!b) return;
    if (!b.value) {
      b.style.height = "";
      return;
    }
    if (b.scrollHeight > b.clientHeight + 1 && b.clientHeight < 140)
      b.style.height = Math.min(140, b.scrollHeight + 2) + "px";
  };
  useEffect(grow, []); // a long draft coming back gets its height back too
  const set = (t: string) => {
    setText(t);
    requestAnimationFrame(() => {
      grow();
      box.current?.focus();
    });
  };
  const send = () => {
    if (!canSend) {
      onNeedTarget?.();
      return;
    }
    // a /command goes as typed, and the quotes wait for the next message
    const quoting = quotes.length > 0 && !text.trim().startsWith("/");
    if (quoting && !hasAnswer(quotes, text) && !files.length) return;
    const t = quoting ? composeQuoted(quotes, text) : text.trim();
    if (files.length) {
      onFiles(
        files.map((x) => x.f),
        t,
      );
      files.forEach((x) => x.url && URL.revokeObjectURL(x.url));
      setFiles([]);
    } else if (t) onText(t);
    else return;
    if (quoting) clearQuotes(quoteFrom);
    setText("");
    requestAnimationFrame(() => {
      grow();
      box.current?.blur();
    }); // sent: the keyboard goes down so you see the chat
  };
  const runCommand = (s: LodgeCommand) => {
    setSlashCursor(-1);
    if (s.tag === "help") {
      setCommandHelp(true);
      box.current?.blur();
      return;
    }
    if (commandTaken.current) return;
    commandTaken.current = true;
    if (typedSlash !== null) setText(""); // keep any ordinary draft while a shortcut runs
    setSlashOpen(false);
    setSlashDismissed(true);
    setCommandHelp(false);
    box.current?.blur();
    onLodgeCommand?.(s.tag);
  };
  const round = "flex-none w-[46px] h-[46px] rounded-full bg-acc grid place-items-center border-0 cursor-pointer";
  const menu =
    "absolute left-2.5 right-2.5 bottom-full mb-1 bg-panel border border-line rounded-field overflow-hidden shadow-raise";
  const sec = "px-3.5 pt-2.5 pb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim";
  const who =
    "flex items-center gap-2.5 w-full text-left px-3.5 py-1.5 border-0 bg-transparent cursor-pointer active:bg-line";

  return (
    <div
      ref={root}
      data-composer
      data-quotes-for={quoteFrom || undefined}
      className="relative bg-panel border-t border-line px-2.5 pt-2.5 pb-[max(10px,env(safe-area-inset-bottom))]"
      data-busy={text || files.length || quotes.length ? "" : undefined}
    >
      {(tagOpts.length > 0 || tagPeople.length > 0) && (
        <div className={menu + " z-20 max-h-[min(210px,34dvh)] overflow-y-auto overscroll-contain touch-pan-y"}>
          {tagPeople.length > 0 && <div className={sec}>Humans · {tagPeople.length}</div>}
          {tagPeople.map((p) => (
            <button
              key={p.email}
              type="button"
              className={who}
              onMouseDown={keep}
              onClick={() => set(text.replace(/@[\w-]*$/, "@" + handle(p) + " "))}
            >
              <img
                src={personAvatar(p.name, p.color, worn.people[p.email])}
                alt=""
                className="w-[30px] h-[30px] rounded-full flex-none"
              />
              <span className="flex-1 min-w-0">
                <span className="block font-mono font-semibold text-sm truncate">{p.name}</span>
                <span className="block text-xs text-dim">
                  {[p.email === host && "host", p.guest && "guest", p.email === me && "you"]
                    .filter(Boolean)
                    .join(" · ") || "member"}
                </span>
              </span>
            </button>
          ))}
          {tagOpts.length > 0 && <div className={sec}>Agents · {tagOpts.length}</div>}
          {tagOpts.map((w) => {
            const o = owner(w.owner);
            return (
              <button
                key={w.wolt}
                type="button"
                className={`${who} ${w.paused ? "opacity-50" : ""}`}
                onMouseDown={keep}
                onClick={() => set(text.replace(/@[\w-]*$/, "@" + w.wolt + " "))}
              >
                <img src={woltFace(w.wolt, w.creature)} alt="" className="pixel w-[30px] h-[30px] flex-none" />
                <span className="flex-1 min-w-0">
                  <span className="block font-mono font-semibold text-sm truncate">{w.display_name || w.wolt}</span>
                  <span className="block text-xs text-dim truncate">
                    {o ? `${o.email === me ? "your" : o.name + "'s"} ${w.creature || "raccoon"}` : w.creature}
                  </span>
                </span>
                {w.paused ? (
                  <span className="flex-none inline-flex items-center gap-1 text-meta font-mono text-dim border border-line rounded-lg px-1.5">
                    <Pause size={10} />
                    paused
                  </span>
                ) : w.wolt in working ? (
                  <span className="flex-none text-meta font-mono text-acc border border-line rounded-lg px-1.5">
                    working…
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      )}
      <AnimatePresence>
        {lodgeSlash !== null && (
          <motion.div
            key="lodge-commands"
            id={slashId}
            role="region"
            aria-label="Actions"
            initial={reduced ? false : { opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1, pointerEvents: "auto" }}
            exit={{ opacity: 0, y: reduced ? 0 : 4, scale: reduced ? 1 : 0.98, pointerEvents: "none" }}
            transition={{ duration: reduced ? 0 : 0.16 }}
            className={menu + " z-20 max-h-[min(330px,45dvh)] overflow-y-auto overscroll-contain touch-pan-y"}
          >
            <div className="px-3.5 pt-3 pb-2 border-b border-line">
              <div className="font-mono font-semibold text-ui text-ink">{commandHelp ? "Command help" : "Actions"}</div>
              <div className="text-xs text-dim mt-0.5">
                {commandHelp
                  ? groupCommands
                    ? "Shortcuts for this chat"
                    : "Shortcuts for this wolt"
                  : "Tap a shortcut to run it"}
              </div>
            </div>
            {commandHelp ? (
              <div className="px-3.5 py-3 text-sm text-ink">
                <p className="m-0">
                  {groupCommands
                    ? "Pause a wolt in this chat, open a wolt's terminal, or open apps."
                    : "Start a session, choose or stop a session, or open apps. Stopping asks for confirmation."}
                </p>
                <p className="my-2 text-xs text-dim">You can still type other slash commands into the message box.</p>
                <button
                  type="button"
                  onClick={() => setCommandHelp(false)}
                  className="border border-line rounded-lg bg-paper px-3 py-2 text-acc cursor-pointer"
                >
                  Back to commands
                </button>
              </div>
            ) : lodgeSlash.length ? (
              <>
                {!groupCommands && (
                  <div className="grid grid-cols-3 gap-2 px-3.5 pt-3">
                    {lodgeSlash
                      .filter((s) => ["new", "sessions", "site"].includes(s.tag))
                      .map((s) => {
                        const Icon = s.tag === "new" ? Plus : s.tag === "sessions" ? MessagesSquare : Globe;
                        return (
                          <GentleButton
                            key={s.tag}
                            type="button"
                            onMouseDown={keep}
                            onClick={() => runCommand(s)}
                            className="flex flex-col items-center justify-center gap-1 h-[72px] rounded-xl border border-line bg-paper text-ink cursor-pointer"
                          >
                            <Icon size={21} className="text-acc" />
                            <span className="text-xs font-semibold">{s.label}</span>
                          </GentleButton>
                        );
                      })}
                  </div>
                )}
                {!groupCommands && <div className="px-3.5 pt-2 font-mono text-tag text-dim uppercase">More</div>}
                {lodgeSlash
                  .filter((s) => !["new", "sessions", "site"].includes(s.tag))
                  .map((s) => {
                    const Icon =
                      s.tag === "terminal" || s.tag === "wolts"
                        ? SquareTerminal
                        : s.tag === "apps"
                          ? LayoutGrid
                          : s.tag === "kill"
                            ? Square
                            : CircleHelp;
                    const i = lodgeSlash.indexOf(s);
                    return (
                      <GentleButton
                        key={s.tag}
                        type="button"
                        onMouseDown={keep}
                        onClick={() => runCommand(s)}
                        className={`flex w-full items-center gap-3 px-3.5 py-2 min-h-12 border-0 border-b border-line text-left cursor-pointer hover:bg-paper ${slashCursor === i ? "bg-paper" : "bg-transparent"}`}
                      >
                        <Icon size={20} className="text-acc flex-none" />
                        <span className="flex-1 min-w-0">
                          <span className="block text-sm font-semibold text-ink">{s.label}</span>
                          <span className="block text-xs text-dim">{s.description}</span>
                        </span>
                      </GentleButton>
                    );
                  })}
              </>
            ) : (
              <p className="m-0 px-3.5 py-3 text-xs text-dim">
                No matching suggestions. You can still type any command.
              </p>
            )}
          </motion.div>
        )}
      </AnimatePresence>
      {deaf.length > 0 && (
        <div className="flex items-center gap-2 mx-1 mb-2 px-3 py-2 rounded-field border border-acc bg-acc-soft text-sm">
          <Pause size={15} className="flex-none text-acc" />
          <span>
            <b className="font-mono">{deaf.join(", ")}</b> {deaf.length > 1 ? "are" : "is"} paused and won't get this.
          </span>
        </div>
      )}
      {lodgeCommandsAllowed && files.length > 0 && text.startsWith("/") && (
        <div className="mx-1 mb-2 px-3 py-2 rounded-field border border-line bg-paper text-xs text-dim">
          Commands aren't run with attachments. Send them separately.
        </div>
      )}
      {full && <div className="pl-11 pb-1 text-xs text-acc">{MOST} at most in one message</div>}
      {soon && (
        <div className={menu + " right-auto min-w-60"}>
          {(
            [
              [Mic, "Voice note", "mic"],
              [Paperclip, "Photo or file", "file"],
            ] as const
          ).map(([Icon, label, what]) => (
            <button
              key={what}
              type="button"
              onClick={() => {
                tap(what);
                setSoon(false);
              }}
              className="flex w-full items-center gap-2.5 px-3.5 py-3 border-0 border-b border-line bg-transparent text-left text-reading cursor-pointer"
            >
              <Icon size={19} className="text-acc" />
              {label}
              <span className="ml-auto text-meta text-dim border border-line rounded-lg px-1.5">soon</span>
            </button>
          ))}
          <div className="px-3.5 py-2 text-meta text-dim">
            Coming soon. We count taps here to choose what to build next.
          </div>
        </div>
      )}
      {quoteFrom && <ReplyToSelection chat={quoteFrom} onQuoted={goTo} />}
      <QuoteBoxes chat={quoteFrom} quotes={quotes} wolts={wolts} onNext={goTo} onDone={() => box.current?.focus()} />
      {files.length > 0 && (
        <div className="flex gap-3 overflow-x-auto pt-2.5 pr-2.5 pb-2 pl-11">
          {files.map((x, i) => (
            <div key={i} className="relative flex-none">
              {x.url ? (
                <img
                  src={x.url}
                  alt={x.f.name}
                  className="block h-20 w-auto max-w-48 object-contain rounded-lg border border-line"
                />
              ) : (
                <div className="h-20 max-w-40 px-2 rounded-lg border border-line bg-paper flex items-center gap-1 text-small font-mono">
                  <FileIcon size={16} className="flex-none text-acc" />
                  <span className="truncate">{x.f.name}</span>
                </div>
              )}
              <button
                type="button"
                aria-label={"Remove " + x.f.name}
                onClick={() => unattach(i)}
                className="absolute -top-1.5 -right-1.5 w-6 h-6 rounded-full bg-ink grid place-items-center border-0 cursor-pointer"
              >
                <X size={14} className="text-white" />
              </button>
            </div>
          ))}
        </div>
      )}
      {/* the buttons stay at the bottom of the box as it grows, where the thumb is */}
      <div className="flex items-end gap-2">
        {/* a lodge phone: the tray is the button that asks to be tapped (a filled one, like Telegram's Menu); the paperclip sits beside it as a round chip */}
        {actions && (
          <GentleButton
            type="button"
            aria-label={lodgeSlash !== null ? "Close actions" : "Open actions"}
            aria-expanded={lodgeSlash !== null}
            aria-controls={slashId}
            onClick={() => {
              commandTaken.current = false;
              setCommandHelp(false);
              setSlashCursor(-1);
              const open = lodgeSlash !== null;
              setSlashOpen(!open);
              setSlashDismissed(open);
              box.current?.blur();
            }}
            className="flex-none w-[42px] h-[42px] mb-0.5 rounded-full bg-acc grid place-items-center border-0 cursor-pointer shadow-[0_2px_6px_color-mix(in_srgb,var(--color-acc)_33%,transparent),inset_0_1px_0_#ffffff40]"
          >
            <Zap size={21} className="text-white" fill="currentColor" />
          </GentleButton>
        )}
        <button
          type="button"
          aria-label={soon ? "Close" : "Attach"}
          onClick={() => (relayRoom ? comingSoon() : pick.current?.click())}
          className={
            actions
              ? "flex-none w-[42px] h-[42px] mb-0.5 rounded-full bg-paper border border-line grid place-items-center cursor-pointer active:scale-90 transition-transform"
              : "flex-none w-9 h-[46px] grid place-items-center border-0 bg-transparent cursor-pointer"
          }
        >
          {soon ? (
            <X size={actions ? 20 : 23} className="text-acc" />
          ) : (
            <Paperclip size={actions ? 20 : 23} className={actions ? "text-ink" : "text-acc"} />
          )}
        </button>
        <input
          ref={pick}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            const f = [...(e.target.files || [])];
            e.target.value = "";
            if (f.length) attach(f);
          }}
        />
        {/* the words are drawn by the layer underneath, so an @name shows in the room's colour as you type, like in a sent message;
            the box on top stays a plain textarea (its own letters are transparent, its caret and selection are not) */}
        <div className="relative flex-1 min-w-0 mb-px">
          <div
            ref={mirror}
            aria-hidden
            className={`absolute inset-0 overflow-hidden pointer-events-none bg-paper border border-transparent rounded-field px-3 ${showSlashButton ? "pr-11" : ""} py-2.5 text-base leading-snug text-ink whitespace-pre-wrap break-words`}
          >
            {text.split(/((?:^|\s)@[\w-]+)/g).map((part, i) => {
              const m = part.match(/^(\s?)@([\w-]+)$/);
              return m && known.has(m[2].toLowerCase()) ? (
                <span key={i}>
                  {m[1]}
                  <span className="text-acc">@{m[2]}</span>
                </span>
              ) : (
                part
              );
            })}
            {"\u200b"}
          </div>
          <textarea
            ref={(el) => {
              box.current = el;
              if (inputRef) inputRef.current = el;
            }}
            rows={1}
            value={text}
            aria-label={placeholder || "Message"}
            placeholder={
              quotes.length > 1
                ? "$ anything else?"
                : quotes.length
                  ? "$ reply"
                  : showSlashButton
                    ? "$ message"
                    : placeholder || "$ message, @wolt, or /"
            }
            onChange={(e) => {
              commandTaken.current = false;
              setCommandHelp(false);
              setSlashOpen(false);
              setSlashDismissed(false);
              setSlashCursor(-1);
              setText(e.target.value);
              grow();
            }}
            onScroll={(e) => {
              if (mirror.current) mirror.current.scrollTop = e.currentTarget.scrollTop;
            }}
            onKeyDown={(e) => {
              if (lodgeSlash !== null) {
                if (e.key === "Escape") {
                  e.preventDefault();
                  setCommandHelp(false);
                  setSlashOpen(false);
                  setSlashDismissed(true);
                  setSlashCursor(-1);
                  return;
                }
                if (!commandHelp && lodgeSlash.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
                  e.preventDefault();
                  setSlashCursor((i) =>
                    e.key === "ArrowDown" ? (i + 1) % lodgeSlash.length : i <= 0 ? lodgeSlash.length - 1 : i - 1,
                  );
                  return;
                }
                if (!commandHelp && e.key === "Enter" && !e.shiftKey && slashCursor >= 0 && lodgeSlash[slashCursor]) {
                  e.preventDefault();
                  runCommand(lodgeSlash[slashCursor]);
                  return;
                }
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing && !("ontouchstart" in window)) {
                e.preventDefault();
                send();
              }
            }}
            onPaste={(e) => {
              // a pasted picture (or file) is attached like one from the paperclip; text pastes as usual
              const f = [...e.clipboardData.items]
                .filter((i) => i.kind === "file")
                .map((i) => i.getAsFile())
                .filter((x): x is File => !!x);
              if (f.length && !relayRoom) {
                e.preventDefault();
                attach(f);
              } // a room through the relay carries text only, for now
            }}
            className={`relative block w-full resize-none bg-transparent text-transparent caret-ink border border-line rounded-field px-3 ${showSlashButton ? "pr-11" : ""} py-2.5 text-base leading-snug outline-none focus:shadow-[0_0_0_1px_var(--color-acc)] placeholder:font-mono placeholder:text-dim`}
          />
          {showSlashButton && (
            <GentleButton
              type="button"
              aria-label={lodgeSlash !== null ? "Close slash commands" : "Open slash commands"}
              aria-expanded={lodgeSlash !== null}
              aria-controls={slashId}
              onMouseDown={keep}
              onClick={() => {
                commandTaken.current = false;
                setCommandHelp(false);
                setSlashCursor(-1);
                const open = lodgeSlash !== null;
                setSlashOpen(!open);
                setSlashDismissed(open);
              }}
              className="absolute right-1 bottom-1 w-9 h-9 grid place-items-center rounded-lg border-0 bg-transparent font-mono text-sm font-semibold text-acc cursor-pointer hover:bg-line"
            >
              /
            </GentleButton>
          )}
        </div>
        {text.trim() || files.length || relayRoom || (quotes.length && hasAnswer(quotes, text)) ? (
          // pressing send doesn't take focus from the box: otherwise the keyboard starts closing, the button moves away
          // under the finger, and the tap only closes the keyboard
          <GentleButton
            type="button"
            aria-label="Send"
            aria-disabled={!canSend || undefined}
            className={`${round} ${canSend ? "" : "opacity-40"}`}
            onPointerDown={(e) => e.preventDefault()}
            onMouseDown={(e) => e.preventDefault()}
            onClick={send}
          >
            <SendHorizontal size={22} className="text-white" />
          </GentleButton>
        ) : (
          <IconButton
            press="none"
            label="Talk"
            size="xl"
            tone="accent"
            round
            aria-disabled={!canSend || undefined}
            className={canSend ? undefined : "opacity-40"}
            onPointerDown={(e) => e.preventDefault()}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              if (!canSend) {
                onNeedTarget?.();
                return;
              }
              box.current?.blur();
              onMic();
            }}
            icon={<Mic size={24} className="text-white" />}
          />
        )}
      </div>
    </div>
  );
}
