// Pure session-stream grouping, page-origin canonicalization, and postMessage validation.
import type { Msg, PageOrigin, State } from "./room";
import { isReplyMsg, isRoutingNote, rootFresh, unread } from "./Threads";

export { isReplyMsg, isRoutingNote };

export type ThreadSummary = {
  id: string;
  root: Msg;
  replies: Msg[];
  origin?: PageOrigin;
  fresh: boolean;
  lastAt: number;
};

export type SessionStreamModel = {
  mode: "plain" | "stream" | "thread";
  wolt: string;
  session: string;
  isDraft: boolean;
  list: Msg[];
  branchReplies?: Map<string, Msg[]>;
  branchIds?: Set<string>;
  threads: ThreadSummary[];
  parentChatId: string;
  origin?: PageOrigin;
};

export function shortSession(wolt: string, session: string): string {
  if (!session) return "";
  if (session === "recent") return "most recent";
  if (session === "new") return "new session";
  const prefix = wolt ? `${wolt}-` : "";
  const trimmed = prefix && session.startsWith(prefix) ? session.slice(prefix.length) : session;
  return trimmed.replace(/-[0-9a-f]{6}$/, "");
}

export function replyCount(list?: Msg[]): number {
  return list ? list.filter(isReplyMsg).length : 0;
}

const WOLT_NAME = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;

function hasAsciiControl(s: string): boolean {
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    if (c < 32 || c === 127) return true;
  }
  return false;
}

export function sanitizeQuote(raw: unknown): string {
  if (typeof raw !== "string" || !raw) return "";
  const norm = raw.replace(/\r\n?/g, "\n");
  let out = "";
  for (let i = 0; i < norm.length && out.length < 2048; i++) {
    const c = norm.charCodeAt(i);
    if (c === 9 || c === 10 || (c >= 32 && c !== 127)) out += norm[i];
  }
  return out;
}

export function canonicalSitePage(rawPage: unknown, wolt: string): string {
  if (typeof rawPage !== "string" || !WOLT_NAME.test(wolt)) return "";
  const clean = rawPage.trim().split(/[?#]/, 1)[0] || "";
  if (!clean || clean.length > 512 || clean.includes("\\") || clean.includes("//") || hasAsciiControl(clean)) return "";
  const prefix = `/wolt/${wolt}/site`;
  if (clean === prefix || clean === `${prefix}/`) return `${prefix}/`;
  if (!clean.startsWith(`${prefix}/`)) return "";
  const rel = clean.slice(prefix.length + 1);
  const trailing = rel.endsWith("/");
  const rawSegs = (trailing ? rel.slice(0, -1) : rel).split("/");
  const segs: string[] = [];
  for (const seg of rawSegs) {
    if (!seg) return "";
    let dec = seg;
    if (seg.includes("%")) {
      try {
        dec = decodeURIComponent(seg);
      } catch {
        return "";
      }
    }
    if (!dec || dec === "." || dec === ".." || /[/?#\\%]/.test(dec) || hasAsciiControl(dec)) return "";
    segs.push(dec);
  }
  const joined = `${prefix}/${segs.join("/")}${trailing ? "/" : ""}`;
  return joined.length <= 512 ? joined : "";
}

export function parsePageQuoteMessage(
  data: unknown,
  expectedWolt = "",
): { wolt: string; page: string; quote: string; id?: string } | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (d.shellphone !== 1 || d.type !== "page-quote") return null;
  const wolt = typeof d.wolt === "string" && d.wolt.trim() ? d.wolt.trim() : expectedWolt;
  if (!wolt || (expectedWolt && wolt !== expectedWolt)) return null;
  const page = canonicalSitePage(d.page, wolt);
  if (!page) return null;
  const id = typeof d.id === "string" && d.id.length <= 128 ? d.id : undefined;
  return { wolt, page, quote: sanitizeQuote(d.quote), ...(id !== undefined ? { id } : {}) };
}

export function readEmbedQuery(search: string) {
  const asked = new URLSearchParams(search);
  // An app's page can write this address itself. It says which app and nothing else: no chat, wolt, page or quote.
  const q = asked.has("app") ? new URLSearchParams() : asked;
  const wolt = (q.get("wolt") || "").trim();
  const rawQ = q.get("quote");
  const rawT = (q.get("thread") || "").trim();
  return {
    wolt,
    page: wolt ? canonicalSitePage(q.get("page") || "", wolt) : "",
    quote: sanitizeQuote(rawQ),
    hasQuote: rawQ !== null,
    thread: /^[A-Za-z0-9_.:-]{1,128}$/.test(rawT) ? rawT : "",
  };
}

export function chatWoltOf(root: Msg, list: Msg[], state: State): string {
  if (state.groups?.[root.id]) return "";
  if (root.draft) return root.draft;
  if (root.kind === "wolt" && root.wolt) return root.wolt;
  const inThere = Object.entries(state.who?.[root.id] || {})
    .filter(([, s]) => s === "in")
    .map(([w]) => w);
  if (inThere.length === 1) return inThere[0];
  const fromReply = list.find((m) => m.kind === "wolt")?.wolt;
  if (fromReply) return fromReply;
  const pm = chatOriginOf(root.id, root, state)?.page.match(/^\/wolt\/([A-Za-z0-9][A-Za-z0-9_-]{0,63})\/site\//);
  if (pm) return pm[1];
  const ses = root.session || state.sessions?.[root.id] || "";
  if (ses) {
    const byLen = [...(state.members?.wolts || [])].sort((a, b) => b.wolt.length - a.wolt.length);
    const hit = byLen.find((w) => ses.startsWith(`${w.wolt}-`));
    if (hit) return hit.wolt;
  }
  return "";
}

export function chatSessionOf(chatId: string, root: Msg | undefined, repliesList: Msg[], state: State): string {
  if (state.sessions?.[chatId]) return state.sessions[chatId];
  if (root?.session) return root.session;
  const all = root ? [root, ...repliesList] : repliesList;
  for (let i = all.length - 1; i >= 0; i--) {
    const s = all[i].meta?.session;
    if (s) return s;
  }
  return "";
}

export function chatOriginOf(chatId: string, root: Msg | undefined, state: State): PageOrigin | undefined {
  if (root?.origin?.page) return root.origin;
  const mapped = state.origins?.[chatId];
  return mapped?.page ? { page: mapped.page, quote: mapped.preview || "" } : undefined;
}

export type NewestChat = { id: string; session: string; origin?: PageOrigin };

export function woltChats(wolt: string, roots: Msg[], replies: Map<string, Msg[]>, state: State): Msg[] {
  if (!wolt) return [];
  return roots.filter((r) => !r.draft && chatWoltOf(r, [r, ...(replies.get(r.id) || [])], state) === wolt);
}

export function newestWoltChat(
  wolt: string,
  roots: Msg[],
  replies: Map<string, Msg[]>,
  state: State,
  inSession = "",
): NewestChat | null {
  if (!wolt) return null;
  let best: NewestChat | null = null;
  let bestAt = -Infinity;
  let bestN = -Infinity;
  for (const r of roots) {
    if (r.draft || r.pending || r.failed) continue;
    const rList = replies.get(r.id) || [];
    const all = [r, ...rList];
    if (chatWoltOf(r, all, state) !== wolt) continue;
    const raw = chatSessionOf(r.id, r, rList, state);
    const session = raw === "recent" || raw === "new" ? "" : raw;
    if (inSession && session !== inSession) continue;
    let tail: Msg | undefined;
    for (let i = all.length - 1; i >= 0; i--) {
      const m = all[i];
      if (!m.pending && !m.failed && isReplyMsg(m)) {
        tail = m;
        break;
      }
    }
    if (!tail) continue;
    if (tail.at > bestAt || (tail.at === bestAt && tail.n > bestN)) {
      bestAt = tail.at;
      bestN = tail.n;
      best = { id: r.id, session, origin: chatOriginOf(r.id, r, state) };
    }
  }
  return best;
}

function hydrateRoot(root: Msg, state: State): Msg {
  if (root.origin?.page) return root;
  const origin = chatOriginOf(root.id, root, state);
  return origin ? { ...root, origin } : root;
}

export function sessionStreamFor(
  wolt: string,
  session: string,
  roots: Msg[],
  replies: Map<string, Msg[]>,
  state: State,
  seen: Record<string, number> = {},
  preferPrimaryId = "",
) {
  if (!wolt || !session || !state.lodge) {
    return {
      primaryChatId: "",
      list: [] as Msg[],
      branchReplies: new Map<string, Msg[]>(),
      branchIds: new Set<string>(),
      threads: [] as ThreadSummary[],
    };
  }
  const matching = roots.filter((r) => {
    if (r.draft) return false;
    const rList = replies.get(r.id) || [];
    return chatWoltOf(r, [r, ...rList], state) === wolt && chatSessionOf(r.id, r, rList, state) === session;
  });
  const nonOrigin = matching.filter((r) => !chatOriginOf(r.id, r, state)).sort((a, b) => a.n - b.n);
  const primary = (preferPrimaryId && nonOrigin.find((r) => r.id === preferPrimaryId)) || nonOrigin[0];
  const hydratedBranches = matching.filter((r) => r.id !== primary?.id).map((r) => hydrateRoot(r, state));
  const primaryMsgs = primary ? [primary, ...(replies.get(primary.id) || [])] : [];
  const list = [...primaryMsgs, ...hydratedBranches].sort((a, b) => a.n - b.n);
  const branchReplies = new Map<string, Msg[]>();
  const branchIds = new Set<string>();
  for (const r of hydratedBranches) {
    branchIds.add(r.id);
    branchReplies.set(r.id, replies.get(r.id) || []);
  }
  const threads: ThreadSummary[] = hydratedBranches
    .map((r) => {
      const rList = replies.get(r.id) || [];
      const real = rList.filter(isReplyMsg);
      const tail = real.at(-1);
      return {
        id: r.id,
        root: r,
        replies: rList,
        origin: r.origin,
        fresh: unread(rList, seen[r.id], state.me) || rootFresh(r, seen, state.me),
        lastAt: tail ? tail.at : r.at,
      };
    })
    .sort((a, b) => b.lastAt - a.lastAt);
  return { primaryChatId: primary?.id || "", list, branchReplies, branchIds, threads };
}

export function buildSessionStream(
  chatId: string,
  roots: Msg[],
  replies: Map<string, Msg[]>,
  state: State,
  seen: Record<string, number> = {},
): SessionStreamModel {
  const root = roots.find((r) => r.id === chatId);
  if (!root) return { mode: "plain", wolt: "", session: "", isDraft: false, list: [], threads: [], parentChatId: "" };
  const ownReplies = replies.get(chatId) || [];
  const ownList = [hydrateRoot(root, state), ...ownReplies];
  if (!state.lodge || state.groups?.[chatId]) {
    return { mode: "plain", wolt: "", session: "", isDraft: false, list: ownList, threads: [], parentChatId: "" };
  }
  const wolt = chatWoltOf(root, ownList, state);
  const session = chatSessionOf(chatId, root, ownReplies, state);
  const origin = chatOriginOf(chatId, root, state);
  const isDraft = Boolean(root.draft);
  if (origin) {
    const sibs =
      wolt && session && session !== "recent" && session !== "new"
        ? sessionStreamFor(wolt, session, roots, replies, state, seen)
        : { primaryChatId: "", threads: [] };
    return {
      mode: "thread",
      wolt,
      session,
      isDraft,
      list: ownList,
      threads: sibs.threads,
      parentChatId: sibs.primaryChatId,
      origin,
    };
  }
  if (!wolt || !session || session === "recent" || session === "new" || isDraft) {
    return { mode: "plain", wolt, session, isDraft, list: ownList, threads: [], parentChatId: "" };
  }
  const stream = sessionStreamFor(wolt, session, roots, replies, state, seen, chatId);
  if (stream.primaryChatId !== chatId) {
    return { mode: "plain", wolt, session, isDraft: false, list: ownList, threads: [], parentChatId: "" };
  }
  return {
    mode: "stream",
    wolt,
    session,
    isDraft: false,
    list: stream.list,
    branchReplies: stream.branchReplies,
    branchIds: stream.branchIds,
    threads: stream.threads,
    parentChatId: chatId,
  };
}
