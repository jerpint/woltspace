// Thread pieces, borrowed from Slack: the replies line under a message, and what you've seen.
// Each thread gets a short title and its own color, so with many of them you can still tell them apart at a glance.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { type Ctx, woltFace, voiceInk } from "./Message";
import type { Msg, Wolt } from "./room";
import { personAvatar, woltAvatar } from "./sprites";
import { HATS, hatSize, hatSrc, worn } from "./hats";

export function ago(at: number) {
  const s = Math.max(0, Date.now() / 1000 - at);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

const COLORS = ["#c4531e", "#2e7d9d", "#7a4fb5", "#2e9d57", "#b58a1f", "#c2417a"];
export const threadColor = (id: string) =>
  COLORS[[...id].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) % COLORS.length];
// and a bit of nature, so a thread is "the mushroom one" before you've read a word of it
const EMOJI = [
  "🌲",
  "🍄",
  "🌿",
  "🌾",
  "🌻",
  "🍁",
  "🌊",
  "🪨",
  "🌙",
  "⭐",
  "🔥",
  "🌵",
  "🐚",
  "🪶",
  "🌸",
  "🍂",
  "❄️",
  "🌈",
  "🌰",
  "🪵",
  "💧",
  "☀️",
  "⛰️",
  "🍀",
  "🌷",
  "🪺",
];
export const threadEmoji = (id: string) =>
  EMOJI[[...id].reduce((h, c) => (h * 131 + c.charCodeAt(0)) >>> 0, 11) % EMOJI.length];
// Behind a thread, like Instagram's emoji wallpaper: its one emoji scattered and tilted, faint, over a wash of its color.
// The sheet stays see-through.
// each thread wears one of the Hat Shop's pixel hats: the wallpaper is that hat, scattered and tilted
export const threadHat = (id: string) =>
  HATS[[...id].reduce((h, c) => (h * 131 + c.charCodeAt(0)) >>> 0, 11) % HATS.length].id;
export function threadWallpaper(id: string, wash = true, strong = false) {
  // no wash on a bubble: it keeps its own color; strong on home's rows
  const hat = threadHat(id),
    src = hatSrc(hat)!,
    { w, h } = hatSize(hat),
    color = threadColor(id);
  const k = 30 / Math.max(w, h),
    iw = Math.round(w * k),
    ih = Math.round(h * k);
  const spots: [number, number, number][] = [
    [24, 34, -18],
    [104, 22, 14],
    [64, 88, 8],
    [150, 78, -12],
    [22, 146, 20],
    [116, 150, -8],
  ];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="180" height="180"><g opacity="${strong ? ".42" : ".26"}" style="image-rendering:pixelated">${spots
    .map(
      ([x, y, r]) =>
        `<image href="${src}" x="${x - iw / 2}" y="${y - ih / 2}" width="${iw}" height="${ih}" transform="rotate(${r} ${x} ${y})"/>`,
    )
    .join("")}</g></svg>`;
  const tile = `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
  return wash
    ? {
        backgroundImage: `${tile}, linear-gradient(${color}${strong ? "24" : "12"}, ${color}${strong ? "24" : "12"})`,
        backgroundSize: "180px 180px, auto",
      }
    : { backgroundImage: tile, backgroundSize: "180px 180px" };
}
// the thread's hat, small, as its badge in the header
export function ThreadHat({ id, className = "" }: { id: string; className?: string }) {
  return (
    <img src={hatSrc(threadHat(id))} alt="" className={`pixel inline-block align-[-3px] object-contain ${className}`} />
  );
}
// chats renamed after they started, from the room's state (App fills it on every update, like the hats)
export const named: Record<string, string> = {};
// what each one-wolt chat's session calls its work: the wolt says it, and it changes as the work does
export const sessionTitled: Record<string, string> = {};
export function nameChats(names: Record<string, string> = {}, sessions: Record<string, string> = {}) {
  for (const k in named) delete named[k];
  Object.assign(named, names);
  for (const k in sessionTitled) delete sessionTitled[k];
  Object.assign(sessionTitled, sessions);
}
// the first few words of the message it hangs off, without the @tags in front
export function threadTitle(m?: Msg) {
  if (!m) return "thread";
  // One rule for a chat's name, wherever it is shown: yours if you renamed it, else the one its session has, else
  // the one it started with, else its first words.
  if (named[m.id]) return named[m.id]; // renamed since
  if (sessionTitled[m.id]) return sessionTitled[m.id];
  if (m.title) return m.title; // named when it was started
  const words = (m.text || "")
    .replace(/\s+/g, " ")
    .replace(/^(@[\w-]+[\s,:]*)+/, "")
    .trim()
    .split(" ")
    .filter(Boolean);
  if (!words.length) return m.files?.length ? m.files[0].name : "Voice note";
  return words.slice(0, 6).join(" ") + (words.length > 6 ? "…" : "");
}

// What you've read in each thread: the last message number you saw there. This phone remembers it, and a room that
// keeps read marks (it sends `read` with its state) remembers it too, so another device, or the page freshly added to
// a home screen, shows the same chats as read. Whichever is further along wins; a mark only moves forward.
const tellRoom = (marks: Record<string, number>) => {
  fetch("/api/read", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ marks }),
  }).catch(() => {
    /* the next mark tries again */
  });
};
export function useSeen(kept?: Record<string, number>) {
  const [mine, setMine] = useState<Record<string, number>>(() => {
    try {
      return JSON.parse(localStorage.getItem("threads-seen") || "{}");
    } catch {
      return {};
    }
  });
  const seen = useMemo(() => {
    if (!kept) return mine;
    const both = { ...kept };
    for (const [id, n] of Object.entries(mine)) if (n > (both[id] || 0)) both[id] = n;
    return both;
  }, [mine, kept]);
  const told = useRef(false),
    room = useRef(kept),
    sent = useRef<Record<string, number>>({});
  room.current = kept;
  // once the room's marks are in: hand it what this phone had read before the room kept marks
  useEffect(() => {
    if (!kept || told.current) return;
    told.current = true;
    const ahead = Object.fromEntries(
      Object.entries(mine).filter(([id, n]) => typeof n === "number" && n > (kept[id] || 0)),
    );
    if (Object.keys(ahead).length) tellRoom(ahead);
  }, [kept, mine]);
  const mark = useCallback((id: string, n: number) => {
    if (room.current && Math.max(room.current[id] || 0, sent.current[id] || 0) < n) {
      sent.current[id] = n;
      tellRoom({ [id]: n });
    }
    setMine((s) => {
      if ((s[id] || 0) >= n) return s;
      const next = { ...s, [id]: n };
      try {
        localStorage.setItem("threads-seen", JSON.stringify(next));
      } catch {
        /* fine without */
      }
      return next;
    });
  }, []);
  return { seen, mark };
}
const ROUTING_NOTES = new Set(["switch", "new", "queued", "pick"]);
export const isRoutingNote = (m: Msg) => Boolean(m.meta?.note && ROUTING_NOTES.has(m.meta.note) && !m.meta.icon);
export const isReplyMsg = (m: Msg) => (m.kind === "human" || m.kind === "wolt") && !m.meta?.note;
export const unread = (list: Msg[], seen: number | undefined, me: string) =>
  list.some(
    (m) =>
      m.n > (seen || 0) &&
      (m.kind === "human" || m.kind === "wolt") &&
      !isRoutingNote(m) &&
      !(m.kind === "human" && m.email === me),
  );
// A chat's first message is new too, until you open the chat (or, from before chats, read it in the main chat).
export const rootFresh = (r: Msg, seen: Record<string, number>, me: string) =>
  r.n > Math.max(seen[r.id] || 0, seen.main || 0) && !(r.kind === "human" && r.email === me);

// A message's thread, as a bar along the bottom of its bubble: who replied, how many, a dot when there's something new.
// It's part of the message, so it reads as "tap to open".
// a wolt working in a thread: its face chews right on the thread's row, so you see it from outside without opening it
export function Busy({ wolts, ctx }: { wolts?: Wolt[]; ctx: Ctx }) {
  if (!wolts?.length) return null;
  return (
    <span
      className="flex flex-none items-center gap-1 font-mono text-meta text-acc"
      aria-label={`${wolts.map((w) => w.wolt).join(", ")} working here`}
    >
      {wolts.slice(0, 3).map((w) => (
        <img key={w.wolt} src={woltFace(w.wolt, w.creature)} alt="" className="gnaw-img pixel w-5 h-5" />
      ))}
      working…
    </span>
  );
}

export function ThreadFooter({
  id,
  list,
  fresh,
  ctx,
  onOpen,
  busy,
}: {
  id: string;
  list: Msg[];
  fresh: boolean;
  ctx: Ctx;
  onOpen: () => void;
  busy?: Wolt[];
}) {
  const real = list.filter(isReplyMsg);
  const faces: Msg[] = [];
  for (const m of [...real].reverse())
    if (faces.length < 3 && !faces.some((f) => (f.wolt || f.email) === (m.wolt || m.email))) faces.push(m);
  const face = (m: Msg) => {
    const p = ctx.person(m.kind === "human" ? m.email : m.owner);
    return m.kind === "human" ? personAvatar(p.name, p.color, worn.people[m.email!]) : woltFace(m.wolt, m.creature);
  };
  const last = real.at(-1);
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onOpen();
      }}
      aria-label={
        real.length ? `Open the thread, ${real.length} ${real.length === 1 ? "reply" : "replies"}` : "Open the thread"
      }
      className={`flex w-[calc(100%+20px)] -mx-2.5 -mb-1.5 mt-1.5 items-center gap-2 border-0 border-t border-line rounded-b-xl px-2.5 py-1.5 cursor-pointer text-left active:opacity-60 ${fresh ? "bg-acc-wash" : "bg-[#18100a06]"}`}
    >
      <span className="flex flex-none">
        {faces.map((m, i) => (
          <img
            key={m.id}
            src={face(m)}
            alt=""
            className={`pixel w-5 h-5 rounded-full border-2 border-panel bg-panel ${i ? "-ml-1.5" : ""}`}
          />
        ))}
      </span>
      <b className="text-ui-lg" style={{ color: voiceInk(threadColor(id)) }}>
        {real.length ? `${real.length} ${real.length === 1 ? "reply" : "replies"}` : "Open thread"}
      </b>
      {fresh && <i className="flex-none w-[7px] h-[7px] rounded-full bg-acc" aria-label="new replies" />}
      <span className="flex-1" />
      {busy?.length ? (
        <Busy wolts={busy} ctx={ctx} />
      ) : last ? (
        <span className="flex-none font-mono text-meta text-dim">{ago(last.at)}</span>
      ) : null}
      <ChevronRight className="flex-none text-dim" size={16} />
    </button>
  );
}
