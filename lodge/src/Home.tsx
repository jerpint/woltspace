// A lodge phone's home: your wolts, not a room. It's drawn from a layout (blocks, in order) that the room keeps and any
// of your wolts can rearrange (room.py layout set FILE). A block is data: its type picks one of the drawings below, and
// nothing a wolt writes is ever drawn as HTML. Tap a wolt: its DM (its own chat with you), or a new one.
import { WorkingGlyph } from "./WorkingGlyph";
import { splitAsk } from "./asks.js";
import { useMemo, useState, type ReactNode } from "react";
import { Search, X } from "lucide-react";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import { woltName } from "./room";
import type { Msg, State } from "./room";
import { isReplyMsg, rootFresh } from "./Threads";

export type Block = {
  type: "strip" | "search" | "waiting" | "working" | "grid" | "chats";
  title?: string;
  wolts?: string[];
  limit?: number;
};
// tag: the short name of the session a chat with one wolt talks to, once the lodge has said which
export type Chat = {
  id: string;
  root: Msg;
  last: Msg;
  wolt: string;
  fresh: boolean;
  human?: boolean;
  tag?: string;
  group?: string[];
  unread?: number;
}; // unread: how many new messages (not yours); human: involves a person or proactive wolt message

const ago = (t: number) => {
  const s = Date.now() / 1000 - t;
  return s < 60
    ? "now"
    : s < 3600
      ? `${Math.floor(s / 60)}m`
      : s < 86400
        ? `${Math.floor(s / 3600)}h`
        : new Date(t * 1000).toLocaleDateString(undefined, { weekday: "short" });
};
export const preview = (m: Msg) =>
  (
    (m.kind === "wolt" ? splitAsk(m.text).text || m.text : m.text) ||
    (m.audio ? "🎤 voice note" : m.files?.length ? "📎 file" : m.page ? "📄 " + m.page.title : "")
  ).replace(/\s+/g, " ");

// Whose chat each one is: a chat hanging off a wolt's message is that wolt's; one you started is the wolt alone in it.
export function chatsByWolt(
  roots: Msg[],
  replies: Map<string, Msg[]>,
  state: State,
  seen: Record<string, number>,
): Chat[] {
  const out: Chat[] = [];
  for (const r of roots) {
    const list = [r, ...(replies.get(r.id) || [])],
      last = list.at(-1)!;
    const g = state.groups?.[r.id];
    if (g) {
      // a lodge phone group: you + several wolts; never any one wolt's chat
      const list2 = [r, ...(replies.get(r.id) || [])],
        last2 = list2.at(-1)!;
      const mine2 = (m: Msg) => m.kind === "human" && m.email === state.me;
      const n2 = list2.filter((m) => m.n > (seen[r.id] || 0) && !mine2(m)).length;
      out.push({
        id: r.id,
        root: r,
        last: last2,
        wolt: "",
        group: g.members,
        fresh: n2 > 0 || rootFresh(r, seen, state.me),
        human: true,
        unread: n2,
      });
      continue;
    }
    let wolt = r.draft || (r.kind === "wolt" ? r.wolt || "" : "");
    if (!wolt) {
      const inThere = Object.entries(state.who?.[r.id] || {})
        .filter(([, s]) => s === "in")
        .map(([w]) => w);
      wolt = inThere.length === 1 ? inThere[0] : list.find((m) => m.kind === "wolt")?.wolt || "";
    }
    if (!wolt) continue;
    const mine = (m: Msg) => m.kind === "human" && m.email === state.me;
    const n = list.filter((m) => m.n > (seen[r.id] || 0) && !mine(m)).length;
    const fresh = n > 0 || rootFresh(r, seen, state.me);
    out.push({
      id: r.id,
      root: r,
      last,
      wolt,
      fresh,
      human: list.some(isReplyMsg),
      unread: n,
      tag: (list.filter((m) => m.meta?.session).at(-1)?.meta?.session || "")
        .replace(`${wolt}-`, "")
        .replace(/-[0-9a-f]{6}$/, ""),
    });
  }
  return out.sort((a, b) => b.last.at - a.last.at);
}

export function Home({
  layout,
  state,
  ctx,
  chats,
  strip,
  onWolt,
  onOpen,
}: {
  layout: Block[];
  state: State;
  ctx: Ctx;
  chats: Chat[];
  strip?: ReactNode; // strip: everyone, animated (WoltStrip); a tap opens a wolt's card
  onWolt: (wolt: string) => void;
  onOpen: (id: string) => void;
}) {
  const [query, setQuery] = useState(""),
    [all, setAll] = useState(false);
  const wolts = state.members.wolts.filter((w) => !w.paused);
  // most recently talked to first, then the rest by name
  const recent = useMemo(() => {
    const at = new Map<string, number>();
    for (const c of chats) if (c.wolt && !at.has(c.wolt)) at.set(c.wolt, c.last.at);
    return [...wolts]
      .sort((a, b) => (at.get(b.wolt) || 0) - (at.get(a.wolt) || 0) || a.wolt.localeCompare(b.wolt))
      .map((w) => w.wolt);
  }, [chats, wolts]);
  const working = (w: string) => !!state.working?.[w];
  const waiting = chats.filter((c) => c.fresh && c.last.kind === "wolt");
  const face = (w: string, ring?: "work" | "wait", size = "w-12 h-12") => (
    <span
      className={`relative flex-none ${size} rounded-full ${ring === "work" ? "ring-[3px] ring-working ring-offset-2 ring-offset-paper" : ring === "wait" ? "ring-[3px] ring-waiting ring-offset-2 ring-offset-paper" : ""}`}
    >
      <img src={woltFace(w)} alt="" className={`pixel ${size}`} />
    </span>
  );
  const sec = (t?: string) =>
    t ? (
      <div className="px-4 pt-4 pb-1.5 font-mono font-semibold text-meta tracking-[.08em] uppercase text-dim">{t}</div>
    ) : null;
  const row = (c: Chat, note?: string) => (
    <button
      key={c.id}
      type="button"
      onClick={() => onOpen(c.id)}
      className="w-full flex items-center gap-3 px-4 py-2.5 border-0 border-b border-line bg-transparent text-left cursor-pointer active:bg-wash"
    >
      {c.group ? (
        <span className="relative flex-none w-12 h-12">
          {c.group.slice(0, 3).map((w, i) => (
            <img
              key={w}
              src={woltFace(w)}
              alt=""
              className={`pixel absolute w-8 h-8 rounded-full bg-paper ring-2 ring-paper ${["left-0 top-0", "right-0 top-2", "left-2 bottom-0"][i]}`}
            />
          ))}
        </span>
      ) : (
        <span className="relative flex-none w-12 h-12">
          {face(c.wolt)}
          {!note && working(c.wolt) && <WorkingGlyph wolt={c.wolt} />}
        </span>
      )}
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2">
          {c.group ? (
            <b className="font-mono text-reading truncate">{c.group.join(", ")}</b>
          ) : (
            <b className="font-mono text-reading truncate" style={{ color: voiceInk(woltColor(c.wolt, ctx.wolts)) }}>
              {woltName(c.wolt, ctx.wolts)}
            </b>
          )}
          {c.tag && <span className="flex-none font-mono text-small text-dim">{c.tag}</span>}
          <small className="ml-auto flex-none text-dim text-small">{ago(c.last.at)}</small>
        </span>
        <span className={`block truncate text-body ${c.fresh ? "text-ink font-medium" : "text-dim"}`}>
          {note ? <span className="text-waiting-ink">{note} · </span> : null}
          {c.last.kind === "human" ? "You: " : c.group && c.last.kind === "wolt" ? c.last.wolt + ": " : ""}
          {preview(c.last)}
        </span>
      </span>
      {c.fresh && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" />}
    </button>
  );
  const cell = (w: string) => (
    <button
      key={w}
      type="button"
      onClick={() => onWolt(w)}
      className="flex flex-col items-center gap-1 border-0 bg-transparent cursor-pointer min-w-0 active:scale-95 transition-transform"
    >
      {face(w, working(w) ? "work" : waiting.some((c) => c.wolt === w) ? "wait" : undefined, "w-14 h-14")}
      <span className="max-w-full truncate font-mono text-caption">{w}</span>
    </button>
  );

  const draw = (b: Block, i: number) => {
    if (b.type === "strip") return query ? null : <div key={i}>{strip}</div>;
    if (b.type === "search")
      return (
        <div key={i} className="px-3 pt-3 pb-1">
          <label className="flex items-center gap-2 h-11 px-3 rounded-xl bg-surface border border-line">
            <Search size={17} className="text-dim flex-none" />
            <input
              data-chat-search
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  setQuery("");
                  e.currentTarget.blur();
                }
              }}
              placeholder={b.title || "Search your wolts"}
              className="flex-1 min-w-0 border-0 outline-0 bg-transparent text-lead"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear"
                onClick={() => setQuery("")}
                className="border-0 bg-transparent text-dim cursor-pointer"
              >
                <X size={17} />
              </button>
            )}
          </label>
        </div>
      );
    if (query) return null; // searching: only the search and its results
    if (b.type === "waiting")
      return waiting.length ? (
        <div key={i}>
          {sec(`${b.title || "Waiting on you"} · ${waiting.length}`)}
          {waiting.slice(0, b.limit || 5).map((c) => row(c, "waiting on you"))}
        </div>
      ) : null;
    if (b.type === "working") {
      const busy = recent.filter(working);
      return busy.length ? (
        <div key={i}>
          {sec(b.title || "Working now")}
          <div className="flex gap-3 px-4 pb-1 overflow-x-auto">{busy.map(cell)}</div>
        </div>
      ) : null;
    }
    if (b.type === "grid") {
      const list = b.wolts?.length ? b.wolts.filter((w) => wolts.some((x) => x.wolt === w)) : recent;
      const cap = all ? list.length : b.limit || 8,
        more = list.length - cap;
      return (
        <div key={i}>
          {sec(b.title || "Your wolts")}
          <div className="grid grid-cols-4 gap-x-2 gap-y-3 px-3">
            {list.slice(0, cap).map(cell)}
            {more > 0 && (
              <button
                type="button"
                onClick={() => setAll(true)}
                className="flex flex-col items-center gap-1 border-0 bg-transparent cursor-pointer"
              >
                <span className="w-14 h-14 rounded-full grid place-items-center bg-wash-mid font-mono text-body text-dim">
                  +{more}
                </span>
                <span className="font-mono text-caption text-dim">all</span>
              </button>
            )}
          </div>
        </div>
      );
    }
    if (b.type === "chats")
      return chats.length ? (
        <div key={i}>
          {sec(b.title || "Recent")}
          {chats.slice(0, b.limit || 30).map((c) => row(c))}
        </div>
      ) : null;
    return null;
  };
  const found = query ? recent.filter((w) => w.toLowerCase().includes(query.trim().toLowerCase())) : [];
  return (
    <div className="pb-28">
      {layout.map(draw)}
      {query &&
        (found.length ? (
          found.map((w) => {
            const c = chats.find((x) => x.wolt === w);
            return c ? (
              row(c)
            ) : (
              <button
                key={w}
                type="button"
                onClick={() => onWolt(w)}
                className="w-full flex items-center gap-3 px-4 py-2.5 border-0 border-b border-line bg-transparent text-left cursor-pointer active:bg-wash"
              >
                {face(w)}
                <span className="flex-1 min-w-0">
                  <b className="font-mono text-reading" style={{ color: voiceInk(woltColor(w, ctx.wolts)) }}>
                    {w}
                  </b>
                  <span className="block text-body text-dim">Start a chat</span>
                </span>
              </button>
            );
          })
        ) : (
          <p className="text-center text-dim font-mono text-xs mt-6">No wolt called “{query}”.</p>
        ))}
    </div>
  );
}
