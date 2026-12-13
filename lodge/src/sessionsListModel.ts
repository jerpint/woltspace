// Pure data model for SessionsList: joins lodge-wide sessions with phone chats, classifies shadow vs. linked sessions,
// and handles search, wolt filtering, sorting and grouping. Zero DOM or React dependencies.
import type { Chat } from "./Home";
import type { LodgeSession, State } from "./room";

export type SessionSort = "recent" | "status" | "wolt";
export type SessionState = "waiting" | "working" | "resting" | "stopped";

export type EnrichedSession = {
  session: LodgeSession;
  tag: string;
  chat?: Chat;
  shadow: boolean; // live session with no linked phone chat yet (IWCL, CLI, cron, helper, Telegram, etc.)
  state: SessionState;
  unread: number;
  lastAt: number;
  headline: string;
  engineLine: string;
};

export function shortSessionTag(name: string, wolt: string): string {
  const prefix = `${wolt}-`;
  const withoutWolt = wolt && name.startsWith(prefix) ? name.slice(prefix.length) : name;
  return withoutWolt.replace(/-[0-9a-f]{6}$/, "") || name;
}

export function sessionAgo(ts: number, nowSec = Date.now() / 1000): string {
  if (!ts) return "";
  const d = Math.max(0, nowSec - ts);
  if (d < 60) return "now";
  if (d < 3600) return `${Math.floor(d / 60)}m`;
  if (d < 86400) return `${Math.floor(d / 3600)}h`;
  return `${Math.floor(d / 86400)}d`;
}

function statusRank(s: SessionState): number {
  if (s === "waiting") return 0;
  if (s === "working") return 1;
  if (s === "resting") return 2;
  return 3;
}

export function cleanPreview(text: string): string {
  return text
    .replace(/\*\*|__|~~|`/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function chatFallbackLine(chat?: Chat): string {
  if (!chat) return "";
  const text = cleanPreview(chat.last.text || chat.root.text || "");
  if (text) return text;
  if (chat.last.audio) return "Voice note";
  if (chat.last.files?.length) return "File";
  if (chat.last.page) return chat.last.page.title;
  return "";
}

// Single place that decides whether a live session is currently working, so a real per-session engine signal can swap
// in later without touching the list or row code.
export function isSessionWorking(
  session: LodgeSession,
  chat: Chat | undefined,
  state: Pick<State, "working" | "working_in">,
): boolean {
  const workingIn = state.working_in?.[session.wolt] || [];
  return chat ? workingIn.includes(chat.id) || !!state.working?.[session.wolt] : !!state.working?.[session.wolt];
}

export function buildSessionItems(
  sessions: LodgeSession[],
  chats: Chat[],
  state: Pick<State, "working" | "working_in">,
  opts: { earlier?: boolean; chatTitle?: (chat: Chat) => string } = {},
): EnrichedSession[] {
  const directChats = chats.filter((c) => !c.group);
  const byId = new Map(directChats.map((c) => [c.id, c]));
  const byWoltTag = new Map<string, Chat>();
  for (const c of directChats) {
    if (c.wolt && c.tag) {
      const key = `${c.wolt}\0${c.tag}`;
      if (!byWoltTag.has(key)) byWoltTag.set(key, c);
    }
  }

  return sessions.map((session) => {
    const tag = shortSessionTag(session.name, session.wolt);
    const chat = (session.chat ? byId.get(session.chat) : undefined) ?? byWoltTag.get(`${session.wolt}\0${tag}`);
    const shadow = !chat;
    const waiting = Boolean(chat?.fresh && chat.last.kind === "wolt");
    const working = isSessionWorking(session, chat, state);
    const itemState: SessionState = opts.earlier ? "stopped" : waiting ? "waiting" : working ? "working" : "resting";
    const titleFromChat = chat && opts.chatTitle ? opts.chatTitle(chat) : "";
    const headline = cleanPreview(session.title || session.summary || titleFromChat || chatFallbackLine(chat));
    const engineLine = [session.harness, session.model].filter(Boolean).join(" · ");
    const lastAt = Math.max(session.at || 0, chat?.last.at || 0);
    return {
      session,
      tag,
      chat,
      shadow,
      state: itemState,
      unread: chat?.unread || 0,
      lastAt,
      headline,
      engineLine,
    };
  });
}

export function filterAndSortSessions(
  items: EnrichedSession[],
  opts: { query: string; wolt: string; sort: SessionSort },
): EnrichedSession[] {
  const q = opts.query.trim().toLowerCase();
  const filtered = items.filter((item) => {
    if (opts.wolt && opts.wolt !== "all" && item.session.wolt !== opts.wolt) return false;
    if (!q) return true;
    const hay = [
      item.session.wolt,
      item.session.name,
      item.tag,
      item.headline,
      item.session.summary,
      item.engineLine,
      item.shadow ? "no chat shadow" : "chat",
    ]
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });

  return [...filtered].sort((a, b) => {
    if (opts.sort === "status") {
      return statusRank(a.state) - statusRank(b.state) || b.lastAt - a.lastAt;
    }
    if (opts.sort === "wolt") {
      return a.session.wolt.localeCompare(b.session.wolt) || b.lastAt - a.lastAt;
    }
    return b.lastAt - a.lastAt;
  });
}

export function filterGroups(
  chats: Chat[],
  opts: { query: string; wolt: string; groupTitle?: (chat: Chat) => string },
): Chat[] {
  const q = opts.query.trim().toLowerCase();
  return chats
    .filter((c) => !!c.group)
    .filter((g) => {
      const members = g.group || [];
      if (opts.wolt && opts.wolt !== "all" && !members.includes(opts.wolt)) return false;
      if (!q) return true;
      const title = opts.groupTitle ? opts.groupTitle(g) : "";
      const hay = [title, ...members, g.last.text || ""].join(" ").toLowerCase();
      return hay.includes(q);
    })
    .sort((a, b) => {
      const aw = a.fresh && a.last.kind === "wolt" ? 0 : 1;
      const bw = b.fresh && b.last.kind === "wolt" ? 0 : 1;
      return aw - bw || b.last.at - a.last.at;
    });
}

export type GroupsMode = "split" | "unified";
export type UnifiedEntry =
  | { kind: "group"; chat: Chat; rank: number; at: number }
  | { kind: "session"; item: EnrichedSession; rank: number; at: number };

export function mergeGroupsAndSessions(groups: Chat[], sessions: EnrichedSession[], sort: SessionSort): UnifiedEntry[] {
  const entries: UnifiedEntry[] = [
    ...groups.map((chat) => ({
      kind: "group" as const,
      chat,
      rank: chat.fresh && chat.last.kind === "wolt" ? 0 : 2,
      at: chat.last.at,
    })),
    ...sessions.map((item) => ({
      kind: "session" as const,
      item,
      rank: statusRank(item.state),
      at: item.lastAt,
    })),
  ];
  return entries.sort((a, b) => (sort === "status" ? a.rank - b.rank || b.at - a.at : b.at - a.at));
}

export function groupSessionsByWolt(items: EnrichedSession[]): Array<{ wolt: string; sessions: EnrichedSession[] }> {
  const map = new Map<string, EnrichedSession[]>();
  for (const item of items) {
    const list = map.get(item.session.wolt);
    if (list) list.push(item);
    else map.set(item.session.wolt, [item]);
  }
  return [...map.entries()].map(([wolt, sessions]) => ({ wolt, sessions }));
}

export function liveWoltCounts(items: EnrichedSession[]): Array<{ wolt: string; count: number }> {
  const counts = new Map<string, number>();
  for (const item of items) counts.set(item.session.wolt, (counts.get(item.session.wolt) || 0) + 1);
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([wolt, count]) => ({ wolt, count }));
}

// 1:1 phone chats whose session is not currently in the live list (sleeping, stopped, draft, or offline mock).
export function unlinkedDirectChats(
  chats: Chat[],
  liveItems: EnrichedSession[],
  opts: { query: string; wolt: string; chatTitle?: (chat: Chat) => string },
): Chat[] {
  const linked = new Set(liveItems.map((x) => x.chat?.id).filter((id): id is string => Boolean(id)));
  const q = opts.query.trim().toLowerCase();
  return chats
    .filter((c) => !c.group && !linked.has(c.id))
    .filter((c) => {
      if (opts.wolt && opts.wolt !== "all" && c.wolt !== opts.wolt) return false;
      if (!q) return true;
      const title = opts.chatTitle ? opts.chatTitle(c) : "";
      const hay = [c.wolt, c.tag || "", title, c.last.text || "", c.root.text || ""].join(" ").toLowerCase();
      return hay.includes(q);
    })
    .sort((a, b) => {
      const aw = a.fresh && a.last.kind === "wolt" ? 0 : 1;
      const bw = b.fresh && b.last.kind === "wolt" ? 0 : 1;
      return aw - bw || b.last.at - a.last.at;
    });
}
