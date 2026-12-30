// One bubble: who said it, the words (with @tags), a voice note with its words, a file or picture, a card.
import { look } from "./look";
import { splitAsk, askState } from "./asks.js";
import { relayRoom } from "./relay";
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { animate } from "motion/react";
import { takeSentMotion } from "./sentMotion";
import { phoneMotion } from "./motionStyle";
import {
  ArrowLeftRight,
  ChevronDown,
  CircleOff,
  Info,
  Mail,
  MessagesSquare,
  PawPrint,
  RotateCw,
  Sparkles,
  Square,
  TriangleAlert,
} from "lucide-react";
import { Card } from "./Card";
import { PageInline } from "./Page";
import { IconButton } from "./ui/Button";
import { ShareButton } from "./Share";
import { share } from "./sharefile.js";
import { FileView, canPreview } from "./FileView";
import { woltName } from "./room";
import type { FileInfo, Msg, Person, Wolt } from "./room";
import type { Got } from "./pages.js";
import { personAvatar, woltAvatar } from "./sprites";
import { worn } from "./hats";
import { mentionNames } from "./mentions.js";
import { useVoicePeaks } from "./voicePeaks";
import { Markdown } from "./Markdown";
import { Reactable, Reactions, type Reaction } from "./React";
import { QuoteCard } from "./ui/QuoteCard";
import { QuoteBy } from "./QuoteBy";
import { readQuoted } from "./quotes.js";

// How a page reaches its room. Components never call a server themselves: the app hands them this door.
export type PageDoor = {
  get: (id: string, after: number, v: number) => Promise<Got>;
  change: (body: string) => Promise<unknown>;
};
export type Ctx = {
  sayIn?: (thread: string, text: string) => void;
  openSession?: (wolt: string, session: string) => void;
  me: string;
  person: (e?: string) => Person;
  wolts: Wolt[];
  people: Person[];
  seen: Record<string, string[]>;
  all: Msg[];
  view: (urls: string[], at?: number, names?: string[]) => void;
  retry?: (cid: string) => void;
  openPage?: (id: string) => void;
  openOrigin?: (page: string) => void;
  busy?: (place: string) => Wolt[];
  openTerminal?: (place: string, wolt: string) => (() => void) | undefined;
  peek?: (place: string, wolt: string, dive: () => void) => ((row: Element) => void) | undefined; // a small window first, then `dive`
  freshChat?: (place: string) => boolean;
  rows?: boolean;
  compact?: boolean;
  openWho?: (who: string) => void;
  openSessions?: () => void;
  reactions?: (id: string) => Reaction[];
  myReaction?: (id: string) => string | undefined;
  react?: (id: string, emoji: string) => void;
  terminals?: Record<string, string>;
  pages?: PageDoor;
}; // openWho: a face tapped anywhere opens its card ("p:email" or "w:name")  // rows: a computer screen's chat, plain lines like Slack instead of bubbles

const IMAGE = /^(png|jpe?g|gif|webp|avif|heic|bmp)$/i,
  VIDEO = /^(mp4|mov|m4v|webm)$/i;
const time = (at: number) => new Date(at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

function Words({ text, ctx, wrap }: { text: string; ctx: Ctx; wrap?: boolean }) {
  const names = useMemo(() => mentionNames(ctx.wolts, ctx.people), [ctx.wolts, ctx.people]); // same rule as the @ picker (mentions.js)
  // markdown, like the classic page and then some (Markdown.tsx): links, lists, tables, code, quotes, headings, and @tags
  // a reply to quoted words is sent numbered and labelled for the agent; in the chat it is each quote with your answer
  const quoted = readQuoted(text);
  if (!quoted) return <Markdown text={text} names={names} wrap={wrap} />;
  return (
    <div className="flex flex-col gap-2 whitespace-normal">
      {quoted.quotes.map((q, i) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a sent message never changes its order
        <div key={i} data-quoted className="rounded-field border border-line bg-paper px-3 py-1.5">
          {q.by && <QuoteBy wolt={q.by} wolts={ctx.wolts} />}
          <div className="text-small text-dim line-clamp-2">“{q.text}”</div>
          {q.answer && (
            <div className="mt-0.5 whitespace-pre-wrap">
              <Markdown text={q.answer} names={names} />
            </div>
          )}
        </div>
      ))}
      {quoted.also && (
        <div className="whitespace-pre-wrap">
          <Markdown text={quoted.also} names={names} />
        </div>
      )}
    </div>
  );
}

// A round play button, a waveform that fills as it plays, and the length. The bars are the note's real loudness,
// measured while it was recorded; a note without them (an older one, a wolt's spoken reply) is measured by the page
// from its sound (voicePeaks.ts). Until then, and when it cannot be read, a flat line, never made-up bars: a silent
// note must look silent.
const FLAT = Array(32).fill(0);
function Player({ src, seconds, peaks, guess }: { src?: string; seconds?: number; peaks?: number[]; guess?: number }) {
  // The button follows your taps, never the audio's own events: tap = play, tap again = pause, as fast as you like.
  // The sound catches up with the last tap. A ring spins while it's meant to play but nothing is coming out yet.
  const a = useRef<HTMLAudioElement>(null),
    tap = useRef(0);
  const [want, setWant] = useState(false),
    [sounding, setSounding] = useState(false);
  const [at, setAt] = useState(0),
    [len, setLen] = useState(seconds || 0);
  const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  const shape = useMemo(() => (peaks?.length ? peaks : FLAT).map((v) => Math.max(0.12, Math.min(1, v / 99))), [peaks]);
  const shown = len || guess || 0,
    done = len ? at / len : 0;
  const toggle = () => {
    const el = a.current;
    if (!el) return;
    const mine = ++tap.current;
    if (want) {
      setWant(false);
      setSounding(false);
      el.pause();
      return;
    }
    setWant(true);
    el.play().catch(() => {
      if (tap.current === mine) {
        setWant(false);
        setSounding(false);
      }
    }); // a later tap already decided
  };
  return (
    <div className="flex items-center gap-2.5 h-9">
      <audio
        ref={a}
        src={src}
        preload="none"
        onPause={(e) => {
          if (!e.currentTarget.ended) {
            setWant(false);
            setSounding(false);
          }
        }} // paused from elsewhere: another note started
        onEnded={() => {
          setWant(false);
          setSounding(false);
          setAt(0);
        }}
        onWaiting={() => setSounding(false)}
        onTimeUpdate={(e) => {
          const t = e.currentTarget.currentTime;
          setAt(t);
          if (t > 0.05 && !e.currentTarget.paused) setSounding(true);
        }}
        onDurationChange={(e) =>
          isFinite(e.currentTarget.duration) && e.currentTarget.duration > 0 && setLen(e.currentTarget.duration)
        }
      />
      <IconButton
        label={want ? "Pause" : "Play"}
        tone="accent"
        round
        disabled={!src}
        onClick={toggle}
        className="relative touch-manipulation"
        icon={
          <>
            {want && !sounding && (
              <i className="absolute -inset-[3px] rounded-full border-2 border-acc-edge border-t-acc animate-spin" />
            )}
            <svg viewBox="0 0 24 24" className="w-4 h-4 fill-white">
              {want ? <path d="M7 5h4v14H7zM13 5h4v14h-4z" /> : <path d="M8 5v14l11-7z" />}
            </svg>
          </>
        }
      />
      <div
        className="flex-1 h-7 flex items-center gap-[2px] cursor-pointer"
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          if (a.current && len) a.current.currentTime = ((e.clientX - r.left) / r.width) * len;
        }}
      >
        {shape.map((v, i) => (
          <i
            key={i}
            className={`flex-1 rounded-full transition-colors ${(i + 0.5) / shape.length <= done ? "bg-acc" : "bg-[#c4b8a4]"}`}
            style={{ height: `${Math.round(v * 100)}%` }}
          />
        ))}
      </div>
      <span className="flex-none font-mono text-meta text-dim tabular-nums">
        {shown ? (!len ? "~" : "") + fmt(want || at ? at : shown) : "–:––"}
      </span>
    </div>
  );
}

// A message the room didn't get: it stays here, and a tap sends the very same one again.
function Unsent({ m, ctx }: { m: Msg; ctx: Ctx }) {
  return (
    <button
      type="button"
      data-tap
      onClick={() => m.cid && ctx.retry?.(m.cid)}
      className="mt-1.5 flex items-center gap-1.5 border-0 bg-transparent p-0 font-mono text-xs text-acc cursor-pointer"
    >
      <RotateCw className="w-3.5 h-3.5" />
      didn't send · tap to send again
    </button>
  );
}

function Voice({ m, ctx }: { m: Msg; ctx: Ctx }) {
  const [open, setOpen] = useState(false);
  const src = m.localUrl || (m.audio && m.audio !== "local" && !relayRoom ? "/voice/" + m.audio : undefined); // through the relay: words only, for now
  const peaks = useVoicePeaks(m.peaks, src);
  return (
    <div className="w-[min(260px,68vw)]">
      <Player
        src={src}
        seconds={m.seconds}
        peaks={peaks}
        guess={m.text ? Math.max(1, m.text.split(/\s+/).length / 2.6) : undefined}
      />
      {m.failed ? (
        <Unsent m={m} ctx={ctx} />
      ) : m.pending ? (
        <div className="h-5 leading-5 mt-1.5 text-xs text-dim flex items-center gap-1.5 animate-[pulse-soft_1.4s_ease-in-out_infinite]">
          <i className="w-[11px] h-[11px] border-2 border-line border-t-acc rounded-full animate-spin" />
          {m.progress || "transcribing"}
        </div>
      ) : m.text ? (
        <div
          data-tap
          onClick={() => setOpen(!open)}
          className={`mt-1.5 text-sm leading-snug whitespace-pre-wrap cursor-pointer ${open ? "" : "line-clamp-1 text-dim"}`}
        >
          <span className="text-acc">{open ? "▾ " : "▸ "}</span>
          {m.text}
        </div>
      ) : null}
    </div>
  );
}

// the pictures sent together sit together: one at its own shape, several as a grid of tiles
function Files({ m, ctx }: { m: Msg; ctx: Ctx }) {
  const pics = m.files!.filter((f) => IMAGE.test(f.type)),
    rest = m.files!.filter((f) => !IMAGE.test(f.type));
  return (
    <>
      {pics.length === 1 && <File f={pics[0]} ctx={ctx} />}
      {pics.length > 1 && (
        <div className="grid grid-cols-2 gap-1 w-[min(260px,68vw)] mb-1">
          {pics.map((f, i) => (
            <img
              key={f.url}
              src={f.url}
              alt={f.name}
              onClick={() =>
                ctx.view(
                  pics.map((p) => p.url),
                  i,
                  pics.map((p) => p.name),
                )
              }
              className="block w-full aspect-[3/4] object-cover rounded-lg cursor-zoom-in"
            />
          ))}
        </div>
      )}
      {rest.map((f) => (
        <File key={f.url} f={f} ctx={ctx} />
      ))}
    </>
  );
}

function File({ f, ctx }: { f: FileInfo; ctx: Ctx }) {
  if (IMAGE.test(f.type))
    return (
      <img
        src={f.url}
        alt={f.name}
        onClick={() => ctx.view([f.url], 0, [f.name])}
        className="block max-w-[min(260px,68vw)] max-h-[320px] rounded-lg cursor-zoom-in mb-1"
      />
    );
  if (VIDEO.test(f.type))
    return (
      <div className="relative w-fit mb-1">
        <video
          src={f.url}
          controls
          playsInline
          preload="metadata"
          className="block max-w-[min(260px,68vw)] rounded-lg"
        />
        <ShareButton
          url={f.url}
          name={f.name}
          className="absolute top-1.5 right-1.5 bg-photo-badge text-white border-0"
        />
      </div>
    );
  return <FileCard f={f} />;
}

// In the home-screen app a link opens in a separate Safari window that isn't signed in to the room, so the file can't
// load there: a tap gets the file here instead and hands it to the phone's share sheet (Quick Look, Save to Files…)
const homeApp = () =>
  typeof window !== "undefined" &&
  (window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as { standalone?: boolean }).standalone === true);
function FileCard({ f }: { f: FileInfo }) {
  const [note, setNote] = useState(""),
    [viewing, setViewing] = useState(false);
  const tap = (e: React.MouseEvent) => {
    if (canPreview(f)) {
      e.preventDefault();
      setViewing(true);
      return;
    } // PDFs, text and code open right here
    if (!homeApp()) return; // in a browser the link downloads as usual
    e.preventDefault();
    setNote("Opening…");
    share(f.url, f.name)
      .then((r) => setNote(r === "again" ? "Tap again to open" : ""))
      .catch(() => {
        setNote("Couldn't get it");
        setTimeout(() => setNote(""), 2500);
      });
  };
  return (
    <div className="flex items-center gap-1 mb-1">
      {viewing && <FileView f={f} onClose={() => setViewing(false)} />}
      <a
        href={f.url}
        target="_blank"
        rel="noopener noreferrer"
        onClick={tap}
        className="flex min-w-0 items-center gap-2 px-2.5 py-2 border border-line rounded-field bg-paper no-underline text-ink"
      >
        <span className="text-xl">📄</span>
        <span className="min-w-0">
          <span className="block font-semibold truncate">{f.name}</span>
          <span className="block font-mono text-meta text-dim">
            {note || (
              <>
                {f.type.toUpperCase()} · {Math.max(1, Math.round(f.size / 1024))} KB
              </>
            )}
          </span>
        </span>
      </a>
      <ShareButton url={f.url} name={f.name} className="flex-none bg-transparent border-0 text-dim" />
    </div>
  );
}

// Changes to a page, said by the room in one line ("maya made 3 changes to Launch plan"): not someone talking, so
// small and centred. A tap opens the page.
function Activity({ m, ctx }: { m: Msg; ctx: Ctx }) {
  const a = m.activity!;
  const who = a.by.map((b) => `${b.name}${b.count > 1 ? ` (${b.count})` : ""}`).join(", ");
  return (
    <div className="flex justify-center px-2.5 mt-2" id={m.id}>
      <button
        type="button"
        data-tap
        onClick={() => ctx.openPage?.(a.page)}
        className="max-w-[85%] truncate rounded-full border-0 bg-line/60 px-3 py-1 font-mono text-meta text-dim cursor-pointer"
      >
        ✎ {who} changed <b className="font-semibold text-ink">{a.title}</b> · {time(m.at)}
      </button>
    </div>
  );
}

// a lodge phone: the lodge's own word that this chat now talks to another session. Not the wolt speaking: a divider,
// so everything under it reads as that session's
const NOTE_ICON: Record<string, typeof Info> = {
  switch: ArrowLeftRight,
  new: PawPrint,
  queued: Mail,
  pick: Sparkles,
  mail: Mail,
  gone: CircleOff,
  warn: TriangleAlert,
  stop: Square,
  info: Info,
};
function SessionNote({ m, ctx }: { m: Msg; ctx: Ctx }) {
  const ses = m.meta?.queued_session || m.meta?.session || "",
    short = m.wolt ? ses.replace(`${m.wolt}-`, "").replace(/-[0-9a-f]{6}$/, "") : ses;
  // one line for everything the lodge announces: a picture, a word or two, the time. A tap opens it up: the lodge's
  // whole sentence, and the way to the chat's sessions (who it talks to, the others, a fresh one)
  const [open, setOpen] = useState(false);
  const plain = m.meta?.note === "lodge",
    Icon = NOTE_ICON[plain ? m.meta?.icon || "info" : m.meta?.note || "switch"] || Info;
  const directChat = !!ctx.freshChat?.(m.thread || "");
  const words = plain
    ? m.meta?.label || m.text || ""
    : m.meta?.note === "pick"
      ? "the lodge's pick"
      : m.meta?.note === "queued" && short
        ? `Queued for · ${short}`
        : m.meta?.note === "new" && short && directChat
          ? `New session · ${short}`
          : m.meta?.note === "switch" && short && directChat
            ? `Now talking to · ${short}`
            : short || "the lodge's pick";
  const said = (m.text || "").replace(/^./, (c) => c.toUpperCase());
  return (
    <div id={m.id} className="mt-3 mb-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-2 px-4 py-0.5 border-0 bg-transparent font-mono text-meta text-dim cursor-pointer active:opacity-60"
      >
        <span className="flex-1 border-t border-line" />
        <span className="flex-none flex items-center gap-1.5 max-w-[75%]">
          <Icon size={13} className="flex-none text-acc" />
          <span className="truncate">{words}</span>
          <span className="flex-none">· {time(m.at)}</span>
          <ChevronDown size={12} className={`flex-none transition-transform ${open ? "rotate-180" : ""}`} />
        </span>
        <span className="flex-1 border-t border-line" />
      </button>
      {open && (
        <div className="mx-auto mt-1.5 max-w-[min(340px,82%)] rounded-xl border border-line bg-surface px-3 py-2 text-center">
          <p className="m-0 text-note leading-snug text-ink">{said}</p>
          {ctx.openSessions && (
            <button
              type="button"
              onClick={ctx.openSessions}
              className="mt-1.5 inline-flex items-center gap-1 h-7 px-2.5 rounded-full border border-line bg-paper font-mono text-caption font-semibold text-acc cursor-pointer active:opacity-60"
            >
              <MessagesSquare size={13} />
              Sessions
            </button>
          )}
        </div>
      )}
    </div>
  );
}

// a lodge phone: this line came from another session of the wolt than the one this chat talks to. Said on the line,
// because an answer typed under it goes to the chat's session, not to the one that wrote this
// The choices a wolt offers under its words (asks.js): rows inside its bubble, in its own colour, the first one (its pick) filled in.
// A tap says those words for you in that chat. Once you have answered, by a tap or in your own words, they are spent.
function Asks({
  m,
  ctx,
  options,
  notes,
  color,
}: {
  m: Msg;
  ctx: Ctx;
  options: string[];
  notes: string[];
  color: string;
}) {
  const thread = m.thread || m.id;
  const later = ctx.all
    .filter((x) => x.kind === "human" && x.email === ctx.me && x.thread === thread && (x.pending || x.n > m.n))
    .map((x) => x.text || "");
  const { open, picked } = askState(options, later),
    live = open && !!ctx.sayIn;
  // Allow and Deny (mirror.py, each with its unseen code) are drawn alike: neither is a recommendation
  const permission = options.some((o) => /^(allow|deny)(\u200b|\u200c|\u200d|\u2060){8}$/i.test(o));
  return (
    <div className="mt-2 mb-1 flex flex-col gap-1.5" role="group" aria-label="Choices">
      {options.map((o, i) => {
        const on = picked === o,
          first = i === 0 && live && !permission;
        return (
          <button
            key={o}
            type="button"
            data-tap
            disabled={!live}
            onClick={(e) => {
              e.stopPropagation();
              ctx.sayIn?.(thread, o);
            }}
            className={`w-full min-h-[44px] flex items-center justify-between gap-2 px-3 py-2 rounded-bubble-sm border-[1.5px] font-mono font-semibold text-body text-left ${live ? "cursor-pointer active:scale-[.99] transition-transform" : "cursor-default"}`}
            style={
              first
                ? { background: color, borderColor: color, color: "#fff" }
                : live
                  ? { background: "var(--color-bubble-glass)", borderColor: tint(color, 0.55), color: voiceInk(color) }
                  : on
                    ? { background: "var(--color-bubble-glass)", borderColor: color, color: "var(--color-ink-bubble)" }
                    : { background: "transparent", borderColor: "var(--color-bubble-line)", color: "var(--color-dim)" }
            }
          >
            <span className="min-w-0 break-words">
              {on ? "✓ " : ""}
              {o}
              {notes[i] && (
                <span
                  className="block mt-0.5 font-sans font-normal text-note leading-snug"
                  style={{
                    opacity: first ? 0.9 : 0.75,
                    color: first ? "#fff" : live || on ? "var(--color-ink-bubble)" : undefined,
                  }}
                >
                  {notes[i]}
                </span>
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function OtherSession({ m, ctx }: { m: Msg; ctx?: Ctx }) {
  const ses = m.meta?.from || "",
    short = m.wolt ? ses.replace(`${m.wolt}-`, "").replace(/-[0-9a-f]{6}$/, "") : ses;
  const openSes = ctx?.openSession;
  const wolt = m.wolt;
  // the chat's own session isn't known yet (the lodge hasn't said): then only who wrote this, no claim about a reply
  if (!m.meta?.session) return null; // the chat's own session isn't known: the bubble names who wrote it, nothing more to say
  return (
    <div title={ses} className="mt-1 font-mono text-label text-dim">
      another session ({short}) · your reply goes to this chat's session
      {openSes && wolt && (
        <>
          {" "}
          ·{" "}
          <button
            type="button"
            onClick={() => openSes(wolt, ses)}
            className="border-0 bg-transparent p-0 font-mono text-label text-acc underline cursor-pointer"
          >
            open {short}
          </button>
        </>
      )}
    </div>
  );
}

export function Message({
  m,
  ctx,
  firstOfRun,
  footer,
  wallpaper,
}: {
  m: Msg;
  ctx: Ctx;
  firstOfRun: boolean;
  footer?: ReactNode;
  wallpaper?: CSSProperties;
}) {
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!takeSentMotion(m.cid || m.id)) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const bubble = row.current?.querySelector<HTMLElement>("[data-bubble]");
    if (bubble)
      animate(
        bubble,
        {
          opacity: [phoneMotion.bubbleStartOpacity, 1],
          y: [phoneMotion.bubbleRise, 0],
          scale: [phoneMotion.bubbleStartScale, 1],
        },
        { duration: phoneMotion.bubbleDuration, ease: "easeOut" },
      );
  }, [m.cid, m.id]);
  if (m.draft)
    return (
      <div className="py-8 px-5 flex flex-col items-center gap-3 text-center text-small text-dim">
        {m.origin?.page && (
          <QuoteCard page={m.origin.page} quote={m.origin.quote} className="w-full max-w-md text-left" />
        )}
        <div>
          A new {m.origin?.page ? "page thread" : "chat"} with <b className="text-ink">{m.draft}</b>. It starts when you
          send your first message.
        </div>
      </div>
    );
  if (m.kind === "activity" && m.activity) return <Activity m={m} ctx={ctx} />;
  if (m.kind === "wolt" && m.meta?.note) return <SessionNote m={m} ctx={ctx} />;
  const human = m.kind === "human",
    mine = human && m.email === ctx.me;
  const ask =
    human || m.audio ? { text: m.text || "", options: [] as string[], notes: [] as string[] } : splitAsk(m.text); // a wolt's last line may offer choices
  // a message you decide on: it offers choices, or says a terminal waits for you. Its code is shown folded, all in view.
  const decides = ask.options.length > 0 || m.meta?.via === "notify (terminal)";
  // an agent's words can be quoted back to it, from the message box of the chat they are in
  const quotable =
    m.kind === "wolt" ? { "data-quotable": m.thread || m.id, "data-quote-n": m.n, "data-quote-by": m.wolt } : {};
  // a lodge phone: which session of the wolt wrote this, small, beside the time (its full name on hover or in Info)
  const wrote = !human ? m.meta?.from || m.meta?.session || "" : "",
    wroteShort = m.wolt ? wrote.replace(`${m.wolt}-`, "").replace(/-[0-9a-f]{6}$/, "") : wrote;
  const owner = human ? m.email : m.owner,
    who = ctx.person(owner);
  const name = human ? who.name : `${woltName(m.wolt, ctx.wolts)} · ${owner === ctx.me ? "yours" : who.name + "'s"}`;
  const avatar = human ? personAvatar(who.name, who.color, worn.people[m.email!]) : woltFace(m.wolt, m.creature);
  const readers = mine ? ctx.seen[m.id] || [] : [];
  const solid: CSSProperties = mine
    ? { backgroundColor: tint(own(ctx.person(ctx.me).color), 0.82) }
    : !human
      ? {
          backgroundColor: tint(woltColor(m.wolt, ctx.wolts), WASH),
          borderColor: tint(woltColor(m.wolt, ctx.wolts), 0.6),
        }
      : {};
  // on a computer screen: bubbles like WhatsApp or Instagram. Yours on the right in the chat's own colour; everyone else on
  // the left on white, their name in their colour on the first of a run, with their face (hat and all) beside it
  if (ctx.rows) {
    const voice = human ? who.color : woltColor(m.wolt, ctx.wolts); // each sender their own light colour, as on the phone
    return (
      <div
        ref={row}
        className={`flex items-end gap-2 px-3 md:px-5 ${firstOfRun ? (ctx.compact ? "mt-2" : "mt-3") : "mt-[3px]"} ${mine ? "justify-end" : ""}`}
        id={m.cid || m.id}
      >
        {!mine &&
          (firstOfRun ? (
            <button
              type="button"
              data-tap
              onClick={(e) => {
                e.stopPropagation();
                ctx.openWho?.(human ? "p:" + m.email : "w:" + m.wolt);
              }}
              aria-label={`${human ? who.name : woltName(m.wolt, ctx.wolts)}'s card`}
              className="flex-none self-start p-0 border-0 bg-transparent cursor-pointer hover:-translate-y-0.5 transition-transform"
            >
              <img src={avatar} alt="" className="pixel w-9 h-9" />
            </button>
          ) : (
            <span className="flex-none w-9" />
          ))}
        <div
          className={`min-w-0 ${m.page ? "w-[94%] md:w-[min(68%,640px)] items-stretch" : `max-w-[82%] md:max-w-[min(68%,720px)] ${mine ? "items-end" : "items-start"}`} flex flex-col`}
        >
          <Reactable m={m} ctx={ctx} mine={mine}>
            <div
              data-bubble
              className={`min-w-0 px-3.5 py-2 border rounded-sheet shadow-[0_1px_1.5px_#18100a14] ${
                mine ? (firstOfRun ? "rounded-tr-chip" : "") : firstOfRun ? "rounded-tl-chip" : ""
              }`}
              style={{
                background: tint(mine ? own(voice) : voice, mine ? 0.8 : human ? 0.86 : WASH),
                borderColor: tint(mine ? own(voice) : voice, 0.6),
              }}
            >
              {!mine && firstOfRun && (
                <div className="flex items-baseline gap-1.5 mb-0.5">
                  <b className="text-ui" style={{ color: voiceInk(voice) }}>
                    {human ? who.name : woltName(m.wolt, ctx.wolts)}
                  </b>
                  {!human && owner && (
                    <span className="font-mono text-label text-dim">
                      {owner === ctx.me ? "yours" : who.name + "'s"}
                    </span>
                  )}
                  {human && who.guest && (
                    <span
                      title="Came in with the invite link: this name wasn't checked"
                      className="font-mono text-label px-1 rounded border border-line text-dim"
                    >
                      guest
                    </span>
                  )}
                </div>
              )}
              {m.origin?.page && (
                <QuoteCard
                  page={m.origin.page}
                  quote={m.origin.quote}
                  compact={ctx.compact}
                  onOpenPage={ctx.openOrigin ? () => ctx.openOrigin?.(m.origin?.page || "") : undefined}
                  className={ctx.compact ? "mb-1" : "mb-1.5"}
                />
              )}
              {m.files?.length ? (
                relayRoom ? (
                  <div className="font-mono text-xs opacity-80 mb-1">
                    [{m.files.length === 1 ? "a file" : m.files.length + " files"}, not shown in this room yet]
                  </div>
                ) : (
                  <Files m={m} ctx={ctx} />
                )
              ) : null}
              {m.pending && m.files?.length && !m.audio ? (
                <div className="h-5 leading-5 mb-1 text-xs text-dim flex items-center gap-1.5 animate-[pulse-soft_1.4s_ease-in-out_infinite]">
                  <i className="w-[11px] h-[11px] border-2 border-line border-t-acc rounded-full animate-spin" />
                  {m.progress || "sending"}
                </div>
              ) : null}
              {m.audio ? (
                <div className="min-w-[260px]">
                  <Voice m={m} ctx={ctx} />
                </div>
              ) : ask.text ? (
                <div
                  {...quotable}
                  className="text-chat leading-[1.45] whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                >
                  <Words text={ask.text} ctx={ctx} wrap={decides} />
                </div>
              ) : null}
              {ask.options.length > 0 && (
                <Asks m={m} ctx={ctx} options={ask.options} notes={ask.notes} color={woltColor(m.wolt, ctx.wolts)} />
              )}
              {m.failed && !m.audio && <Unsent m={m} ctx={ctx} />}
              {m.meta?.from && <OtherSession m={m} ctx={ctx} />}
              <Card msg={m} all={ctx.all} />
              {m.page && <PageInline m={m} ctx={ctx} />}
              <div className="flex justify-end items-center gap-1 -mb-0.5 font-mono text-tag text-dim">
                {wroteShort && (
                  <span title={wrote} className="truncate max-w-[60%]">
                    {wroteShort} ·
                  </span>
                )}
                {time(m.at)}
                {readers.length > 0 && (
                  <span className="inline-flex gap-px" title={"Read by " + readers.join(", ")}>
                    {readers.map((r) => {
                      const w = ctx.wolts.find((x) => x.wolt === r);
                      return <img key={r} alt={r} className="pixel w-[15px] h-[15px]" src={woltFace(r, w?.creature)} />;
                    })}
                  </span>
                )}
              </div>
              {footer}
            </div>
          </Reactable>
          <Reactions m={m} ctx={ctx} mine={mine} />
        </div>
      </div>
    );
  }
  return (
    <div
      ref={row}
      className={`flex items-end gap-1.5 px-2.5 ${firstOfRun ? "mt-2.5" : "mt-1"} ${mine ? "flex-row-reverse" : ""}`}
      id={m.cid || m.id}
    >
      <button
        type="button"
        data-tap
        disabled={!firstOfRun}
        onClick={(e) => {
          e.stopPropagation();
          ctx.openWho?.(human ? "p:" + m.email : "w:" + m.wolt);
        }}
        aria-label={`${human ? who.name : woltName(m.wolt, ctx.wolts)}'s card`}
        className={`flex-none p-0 border-0 bg-transparent cursor-pointer ${firstOfRun ? "" : "invisible"}`}
      >
        <img src={avatar} alt="" className="pixel w-7 h-7 rounded-full" />
      </button>
      {/* a message with a thread sits in a frame of the thread's wallpaper; the message itself stays on its own solid color */}
      <div
        className={`${m.page ? "w-[88%] items-stretch" : `max-w-[80%] ${mine ? "items-end" : "items-start"}`} ${footer ? "min-w-[210px]" : "min-w-0"} flex flex-col`}
      >
        <Reactable m={m} ctx={ctx} mine={mine}>
          <div
            data-bubble
            className={`${footer ? "min-w-[210px]" : "min-w-0"} rounded-xl border ${wallpaper ? "px-2.5 pt-2.5 pb-1.5 bg-paper" : `px-2.5 py-1.5 ${solid.backgroundColor ? "" : "bg-panel"}`} border-line`}
            style={wallpaper ? { ...wallpaper } : solid}
          >
            <div
              className={
                wallpaper
                  ? `rounded-lg border px-2.5 py-1.5 ${solid.backgroundColor ? "" : "bg-panel"} border-line`
                  : ""
              }
              style={wallpaper ? solid : undefined}
            >
              {!mine && firstOfRun && (
                <div
                  className="font-mono text-meta text-dim lowercase mb-0.5"
                  style={!human ? { color: voiceInk(woltColor(m.wolt, ctx.wolts)) } : undefined}
                >
                  [{name}]
                  {human && who.guest && (
                    <span
                      title="Came in with the invite link: this name wasn't checked"
                      className="ml-1 px-1 rounded border border-line normal-case"
                    >
                      guest
                    </span>
                  )}
                </div>
              )}
              {m.origin?.page && (
                <QuoteCard
                  page={m.origin.page}
                  quote={m.origin.quote}
                  compact
                  onOpenPage={ctx.openOrigin ? () => ctx.openOrigin?.(m.origin?.page || "") : undefined}
                  className="mb-1"
                />
              )}
              {m.files?.length ? (
                relayRoom ? (
                  <div className="font-mono text-xs text-dim mb-1">
                    [{m.files.length === 1 ? "a file" : m.files.length + " files"}, not shown in this room yet]
                  </div>
                ) : (
                  <Files m={m} ctx={ctx} />
                )
              ) : null}
              {m.audio ? (
                <Voice m={m} ctx={ctx} />
              ) : ask.text ? (
                <div
                  {...quotable}
                  className="text-reading leading-snug whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
                >
                  <Words text={ask.text} ctx={ctx} wrap={decides} />
                </div>
              ) : null}
              {ask.options.length > 0 && (
                <Asks m={m} ctx={ctx} options={ask.options} notes={ask.notes} color={woltColor(m.wolt, ctx.wolts)} />
              )}
              {m.failed && !m.audio && <Unsent m={m} ctx={ctx} />}
              {m.meta?.from && <OtherSession m={m} ctx={ctx} />}
              <Card msg={m} all={ctx.all} />
              {m.page && <PageInline m={m} ctx={ctx} />}
              <div className="flex justify-end items-center gap-1 mt-0.5 font-mono text-tag text-dim">
                {wroteShort && (
                  <span title={wrote} className="truncate max-w-[60%]">
                    {wroteShort} ·
                  </span>
                )}
                {time(m.at)}
                {readers.length > 0 && (
                  <span className="inline-flex gap-px" title={"Read by " + readers.join(", ")}>
                    {readers.map((r) => {
                      const w = ctx.wolts.find((x) => x.wolt === r);
                      return <img key={r} alt={r} className="pixel w-[15px] h-[15px]" src={woltFace(r, w?.creature)} />;
                    })}
                  </span>
                )}
              </div>
            </div>
            {footer}
          </div>
        </Reactable>
        <Reactions m={m} ctx={ctx} mine={mine} />
      </div>
    </div>
  );
}

// Each agent its own colour, so two agents of one person don't look alike: by its place in the room's list (the same on
// every phone, and no two alike for the first eight), or from its name if it has left the room.
// A wolt's colour: its name, its face and its bubble. Every one of these stays clear of the page's paper once lightened,
// and of the rust that is your own bubble. WASH is how light a wolt's bubble is (1 = white).
const HUES = ["#2f6fa3", "#7a4fb0", "#2f7d6d", "#b0427a", "#1f8fa0", "#5b5bb5", "#3f8a3a"];
export const WASH = 0.84;
// the room's wolts, as of the last update (App fills it, like the hats), so a wolt's face is drawn in its own colour anywhere
export const roomWolts: Wolt[] = [];
export const woltFace = (name = "", creature?: string) =>
  woltAvatar(
    creature || roomWolts.find((w) => w.wolt === name)?.creature || "raccoon",
    ring(woltColor(name, roomWolts)),
    worn.wolts[name],
  );

export function woltColor(name = "", _wolts: Wolt[] = []) {
  // by its name alone: the same colour in every chat, on every screen, whoever else joins
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return HUES[h % HUES.length];
}

// A colour as a light fill (dark: a deep one), and as words on the page: both follow the look (light or dark) by
// themselves, as the browser picks by the page's color-scheme. A browser that can't mix colours gets them worked out here.
const mixes =
  typeof CSS !== "undefined" &&
  !!CSS.supports?.("color", "color-mix(in srgb, red, red)") &&
  !!CSS.supports("color", "light-dark(red, red)");
// each of HUES as it is in the dark: the same hue, lit up. Any other colour (a person's) is only lightened
const LIT: Record<string, string> = {
  "#2f6fa3": "#3fb8ff",
  "#7a4fb0": "#c07bff",
  "#2f7d6d": "#1ff0c8",
  "#b0427a": "#ff5fae",
  "#1f8fa0": "#22e0ff",
  "#5b5bb5": "#8f8bff",
  "#3f8a3a": "#6dfa5c",
  "#c4531e": "#ff7a45",
};
const lit = (hex: string) => (hex.startsWith("var(") ? hex : LIT[hex.toLowerCase()] || mix(hex, "#ffffff", 0.42));
// in the dark a bubble's fill stays calm and only its edge is lit
const inDark = (hex: string, t: number) => (t > 0.7 ? hex : lit(hex));
export const tint = (hex: string, t: number) =>
  mixes
    ? `color-mix(in srgb, var(--color-tint) ${+(t * 100).toFixed(1)}%, light-dark(${hex}, ${inDark(hex, t)}))`
    : look() === "dark"
      ? mix(inDark(hex, t), "#1f1711", t)
      : mix(hex, "#ffffff", t);
export const voiceInk = (hex: string) => (mixes ? `light-dark(${hex}, ${lit(hex)})` : ring(hex));
// a wolt's own colour inside a drawn picture (the ring round its face)
export const ring = (hex: string) => (look() === "dark" ? lit(hex) : hex);
// the disc behind a wolt's face is inside a drawn picture, where tokens don't reach: whoever draws one calls useLook()
// with a theme on the disc stays pale in the dark too, so a wolt is as clear by night as by day
const themed = () => typeof document !== "undefined" && !!document.documentElement.dataset?.theme;
// your own bubble: your colour in the lodge's look, the buttons' colour under a theme of your own
const own = (hex: string) => (themed() && mixes ? "var(--color-acc)" : hex);
export const plate = (hex: string) =>
  look() === "dark" && !themed() ? mix(lit(hex), "#1f1711", 0.84) : mix(hex, "#ffffff", 0.78);

export function mix(hex: string, to: string, t: number) {
  // blend a colour toward white, so text stays readable on it
  const c = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const [a, b] = [c(hex), c(to)];
  return (
    "#" +
    a
      .map((v, i) =>
        Math.round(v + (b[i] - v) * t)
          .toString(16)
          .padStart(2, "0"),
      )
      .join("")
  );
}
