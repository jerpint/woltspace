// Pure data model for Chats mode (per-wolt unified threads) alongside per-session mode.
// Zero DOM or React dependencies. Underlying 1:1 sessions and groups stay unchanged; Chats mode is a view over them.
import type { Chat } from "./Home";
import type { Msg, State } from "./room";
import {
  chatLifecycle,
  explicitChatTitle,
  LIVE_STATUSES,
  shortSessionTag,
  type ActiveListEntry,
  type ChatLifecycle,
  type EnrichedSession,
} from "./sessionsListModel";

export type ListMode = "sessions" | "chats";

export const LIST_MODE_KEY = "lodge-list-mode";
export const LIST_MODE_EVENT = "lodge:list-mode";

export function readListMode(): ListMode {
  try {
    return localStorage.getItem(LIST_MODE_KEY) === "chats" ? "chats" : "sessions";
  } catch {
    return "sessions";
  }
}

export function writeListMode(mode: ListMode): void {
  try {
    localStorage.setItem(LIST_MODE_KEY, mode);
  } catch {
    // not remembered when storage is unavailable
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent<ListMode>(LIST_MODE_EVENT, { detail: mode }));
  }
}

export type ActiveDirectChat = {
  chat: Chat;
  live?: EnrichedSession;
  lastAt: number;
};

export type WoltChatGroup = {
  wolt: string;
  activeChats: ActiveDirectChat[];
  activeUnlinked: EnrichedSession[];
  recentChats: Chat[];
  totalActive: number;
  topChat?: Chat;
  topLive?: EnrichedSession;
  topUnlinked?: EnrichedSession;
  lastAt: number;
  unread: number;
  fresh: boolean;
  working: boolean;
};

export type UnifiedListEntry =
  { kind: "wolt"; group: WoltChatGroup; lastAt: number } | { kind: "group"; chat: Chat; lastAt: number };

export type UnifiedMsgMeta = {
  chatId: string;
  sessionName: string;
  tag: string;
  title: string;
  lifecycle: ChatLifecycle;
  active: boolean;
};

export type UnifiedWoltTimeline = {
  wolt: string;
  messages: Msg[];
  msgMeta: Map<string, UnifiedMsgMeta>;
  activeChats: ActiveDirectChat[];
  recentChats: Chat[];
  defaultTargetChatId: string;
};

export function chatSessionName(chat: Chat, replies: Map<string, Msg[]>, state: State): string {
  if (state.sessions?.[chat.id]) return state.sessions[chat.id];
  if (chat.root.session) return chat.root.session;
  const list = replies.get(chat.id) || [];
  for (let i = list.length - 1; i >= 0; i--) {
    const s = list[i].meta?.session;
    if (s) return s;
  }
  return chat.root.meta?.session || "";
}

export function chatSessionTag(
  chat: Chat,
  live: EnrichedSession | undefined,
  replies: Map<string, Msg[]>,
  state: State,
): string {
  if (live?.tag) return live.tag;
  if (chat.tag) return chat.tag;
  const ses = chatSessionName(chat, replies, state);
  return ses ? shortSessionTag(ses, chat.wolt) : "chat";
}

function isWritableChat(chat: Chat, state: Pick<State, "frozen" | "ended" | "unconfirmed">): boolean {
  return !state.frozen?.[chat.id] && !state.ended?.[chat.id] && !state.unconfirmed?.[chat.id];
}

export function isDirectChatActive(
  chat: Chat,
  live: EnrichedSession | undefined,
  state: Pick<State, "session_info" | "frozen" | "ended" | "unconfirmed">,
): boolean {
  if (chat.group) return false;
  if (!isWritableChat(chat, state)) return false;
  if (live) return true;
  return LIVE_STATUSES.has((state.session_info?.[chat.id]?.status || "").toLowerCase());
}

// Collapses direct 1:1 chats and unlinked live sessions by wolt while keeping group chats as their own rows.
export function buildWoltChatGroups(
  active: ActiveListEntry[],
  recent: Chat[],
  state: Pick<State, "working" | "working_in" | "sessions" | "session_info" | "frozen" | "ended" | "unconfirmed">,
): { activeEntries: UnifiedListEntry[]; recentEntries: UnifiedListEntry[] } {
  const byWolt = new Map<string, WoltChatGroup>();
  const ensure = (wolt: string): WoltChatGroup => {
    let g = byWolt.get(wolt);
    if (!g) {
      g = {
        wolt,
        activeChats: [],
        activeUnlinked: [],
        recentChats: [],
        totalActive: 0,
        lastAt: 0,
        unread: 0,
        fresh: false,
        working: false,
      };
      byWolt.set(wolt, g);
    }
    return g;
  };

  const activeGroups: UnifiedListEntry[] = [];
  const recentGroups: UnifiedListEntry[] = [];

  for (const entry of active) {
    if (entry.kind === "chat") {
      if (entry.chat.group) {
        activeGroups.push({ kind: "group", chat: entry.chat, lastAt: entry.lastAt });
        continue;
      }
      if (!entry.chat.wolt) continue;
      const g = ensure(entry.chat.wolt);
      g.activeChats.push({ chat: entry.chat, live: entry.live, lastAt: entry.lastAt });
    } else {
      const g = ensure(entry.item.session.wolt);
      g.activeUnlinked.push(entry.item);
    }
  }

  for (const chat of recent) {
    if (chat.group) {
      recentGroups.push({ kind: "group", chat, lastAt: chat.last.at || 0 });
      continue;
    }
    if (!chat.wolt) continue;
    const g = ensure(chat.wolt);
    g.recentChats.push(chat);
  }

  const activeEntries: UnifiedListEntry[] = [...activeGroups];
  const recentEntries: UnifiedListEntry[] = [...recentGroups];

  for (const g of byWolt.values()) {
    g.activeChats.sort((a, b) => b.lastAt - a.lastAt);
    g.activeUnlinked.sort((a, b) => b.lastAt - a.lastAt);
    g.recentChats.sort((a, b) => (b.last.at || 0) - (a.last.at || 0));
    g.totalActive = g.activeChats.length + g.activeUnlinked.length;

    const topActiveChat = g.activeChats[0];
    const topUnlinked = g.activeUnlinked[0];
    const topRecent = g.recentChats[0];

    g.topChat = topActiveChat?.chat || topRecent;
    g.topLive = topActiveChat?.live;
    g.topUnlinked = topUnlinked;

    const allChats = [...g.activeChats.map((x) => x.chat), ...g.recentChats];
    g.unread = allChats.reduce((sum, c) => sum + (c.unread || 0), 0);
    g.fresh = allChats.some((c) => c.fresh);
    g.working =
      g.activeChats.some((x) => chatLifecycle(x.chat, x.live, state) === "working") ||
      g.activeUnlinked.some((x) => x.state === "working");

    if (g.totalActive > 0) {
      g.lastAt = Math.max(topActiveChat?.lastAt || 0, topUnlinked?.lastAt || 0);
      activeEntries.push({ kind: "wolt", group: g, lastAt: g.lastAt });
    } else {
      g.lastAt = topRecent?.last.at || 0;
      recentEntries.push({ kind: "wolt", group: g, lastAt: g.lastAt });
    }
  }

  activeEntries.sort((a, b) => b.lastAt - a.lastAt);
  recentEntries.sort((a, b) => b.lastAt - a.lastAt);
  return { activeEntries, recentEntries };
}

// Merges all direct 1:1 chats of one wolt into a chronological timeline, attaching per-message session metadata.
export function buildUnifiedWoltTimeline(
  wolt: string,
  chats: Chat[],
  replies: Map<string, Msg[]>,
  state: State,
  liveByChatId?: Map<string, EnrichedSession>,
): UnifiedWoltTimeline {
  const direct = chats.filter((c) => !c.group && c.wolt === wolt);
  const activeChats: ActiveDirectChat[] = [];
  const recentChats: Chat[] = [];
  const msgMeta = new Map<string, UnifiedMsgMeta>();
  const messages: Msg[] = [];

  for (const chat of direct) {
    const live = liveByChatId?.get(chat.id);
    const active = isDirectChatActive(chat, live, state);
    const lifecycle = chatLifecycle(chat, live, state);
    const sessionName = chatSessionName(chat, replies, state);
    const tag = chatSessionTag(chat, live, replies, state);
    const title = explicitChatTitle(chat, live, state.names, state.session_info);
    const meta: UnifiedMsgMeta = {
      chatId: chat.id,
      sessionName,
      tag,
      title,
      lifecycle,
      active,
    };

    if (active) {
      activeChats.push({ chat, live, lastAt: Math.max(chat.last.at || 0, live?.lastAt || 0) });
    } else {
      recentChats.push(chat);
    }

    const list = [chat.root, ...(replies.get(chat.id) || [])];
    for (const m of list) {
      messages.push(m);
      msgMeta.set(m.cid || m.id, meta);
    }
  }

  activeChats.sort((a, b) => b.lastAt - a.lastAt);
  recentChats.sort((a, b) => (b.last.at || 0) - (a.last.at || 0));
  messages.sort((a, b) => a.n - b.n || a.at - b.at);

  const writableRecent = recentChats.find((c) => isWritableChat(c, state));
  const defaultTargetChatId = activeChats[0]?.chat.id || writableRecent?.id || recentChats[0]?.id || "";

  return {
    wolt,
    messages,
    msgMeta,
    activeChats,
    recentChats,
    defaultTargetChatId,
  };
}

export function unreadDirectChatsForWolt(
  wolt: string,
  chats: Chat[],
  replies: Map<string, Msg[]>,
): Array<{ chatId: string; lastN: number }> {
  const out: Array<{ chatId: string; lastN: number }> = [];
  for (const c of chats) {
    if (c.group || c.wolt !== wolt || !c.fresh) continue;
    const list = replies.get(c.id);
    const last = list?.length ? list.at(-1) : c.root;
    if (last) out.push({ chatId: c.id, lastN: last.n });
  }
  return out;
}
