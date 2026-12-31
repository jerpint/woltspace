// The room's log, as the page sees it. The room server is the only truth: this file only reads /api/state and posts back.
import { useCallback, useEffect, useRef, useState } from "react";
import { call, needsName, onRelayNews, relayRoom } from "./relay";
import { incomingMotionEligible, markSentMotion } from "./sentMotion";
import { applyPatch } from "./patch";
import { answers } from "./roomChanges";
import { remember, snapshot } from "./roomSnapshot";
import { isVisible, onVisibility } from "./visible.js";
import type { ContinuationRef, SessionMeta } from "./sessionsApi";
import type { QuestionPrompt, QuestionReplyStored } from "./question";
export { sendQuestionReply } from "./question";

export type Person = { email: string; name: string; color: string; guest?: boolean }; // guest: came in with the invite link, name not checked
export type Wolt = {
  wolt: string;
  owner: string;
  creature: string;
  voice?: string | null;
  paused?: boolean;
  harness?: string;
  model?: string;
  role?: string;
  description?: string;
  emoji?: string;
  display_name?: string;
}; // a lodge phone: from the wolt's wolt.json  // paused: off, the room hands it nothing

// a wolt's name, wherever one is shown: its own rename if it has one, else its folder name
export const woltName = (id: string | undefined, wolts: Wolt[]): string =>
  (id && wolts.find((w) => w.wolt === id)?.display_name) || id || "";

export type FileInfo = { name: string; type: string; url: string; size: number };
export type CardNode = { type: string; props?: Record<string, any>; children?: CardNode[] };
export type PageRef = { id: string; title: string; line?: string; v: number }; // a page an agent posted (Page.tsx)
export type PageOrigin = { page: string; quote: string };
export type Screen = { app: string; title?: string; path?: string; note?: string; quote?: string }; // what was in front of the owner in an app (appScreen.ts)
export type EmbedApp = { app: string; origin: string; wolt: string };
export type OriginPreview = { page: string; preview: string };
export type SessionItem = { name: string; title: string; summary: string; at: number; terminal: string };
export type Activity = {
  page: string;
  title: string;
  by: { kind: string; name: string; count: number }[];
  from: number;
  to: number;
};
export type Msg = {
  n: number;
  id: string;
  cid?: string;
  title?: string;
  at: number;
  kind: "human" | "wolt" | "patch" | "activity"; // activity: "maya made 3 changes to …", said by the room
  email?: string;
  wolt?: string;
  owner?: string;
  creature?: string;
  text?: string;
  audio?: string;
  seconds?: number;
  peaks?: number[];
  files?: FileInfo[];
  file?: FileInfo;
  card?: CardNode;
  of?: string;
  page?: PageRef;
  activity?: Activity;
  terminal?: string;
  meta?: Record<string, string>; // from a lodge connector: its session's terminal ("Open terminal") and what it knows of it ("Info")
  question?: QuestionPrompt;
  question_reply?: QuestionReplyStored;
  draft?: string; // a chat opened with a wolt and nothing said yet: that wolt. Only on this page; it starts on your first words
  to?: string[]; // new-chat recipients on this page until /api/state brings who or groups
  localUrl?: string;
  pending?: boolean;
  failed?: boolean;
  thread?: string;
  origin?: PageOrigin;
  screen?: Screen;
  session?: string;
  continued_from?: string;
  progress?: string;
};
export type Tab = { slug: string; title: string; v: number };
export type State = {
  cached?: boolean; // a lodge phone: what this phone remembered from last time, shown until the room answers
  more?: boolean;
  version?: string;
  title: string;
  me: string;
  host?: string; // host: the person who can pause or remove any agent
  guest_agents?: boolean; // through the relay: whether guests may bring their own agents (the host turns it off or on)
  members: { people: Person[]; wolts: Wolt[] };
  working: Record<string, unknown>;
  unreachable?: Record<string, number>;
  seen: Record<string, string[]>;
  tabs: Tab[];
  pages?: Record<string, { v: number; n: number }>; // where each page stands: its version and its last change
  // a lodge with a newer Woltspace release out: `direct` installs from the page, otherwise it is a new release line
  update?: {
    installed: string;
    target: string;
    notes: string;
    direct: boolean;
    running?: boolean;
    error?: string;
    attempt?: number;
    since?: number;
  };
  terminal_here?: boolean; // the room is the lodge itself: its terminal page is at this page's own address
  read?: Record<string, number>; // a room that keeps read marks: per chat, the last message number you saw (any device)
  who?: Record<string, Record<string, "in" | "paused">>; // per thread, the agents switched in or paused there (ThreadWho.tsx)
  who_default?: "in" | "out";
  desk?: string; // the host only: where this room's desk bridge is, so its hint is a command that runs from any folder
  working_in?: Record<string, string[]>;
  looks?: Record<string, Record<string, string>>; // each wolt's look, by name: {"hat": id} (hats.ts)
  names?: Record<string, string>; // chats renamed after they started: {thread: name}
  groups?: Record<string, { gid: string; lead: string; members: string[]; closed: boolean }>; // lodge phone groups, by thread
  reactions?: Record<string, { who: string; emoji: string }[]>; // per message: who reacted ("p:email" or "w:agent") and with what
  faces?: Record<string, string>; // what each person wears, by email: "hat-<id>"
  terminals?: Record<string, string>; // for the host only: a link to each of their wolts' terminals on their own lodge
  lodge_url?: string; // a lodge phone, for its host: the lodge's own address, which this page may frame (the host's wolts' sites live there)
  lodge?: boolean; // this room is a lodge phone: one person and their own wolts. The room says so; nothing else is a sign of it
  layout?: import("./Home").Block[];
  active?: string[];
  sessions?: Record<string, string>;
  session_info?: Record<string, SessionMeta>;
  frozen?: Record<string, string>;
  ended?: Record<string, string>;
  unconfirmed?: Record<string, boolean>;
  continued_from?: Record<string, ContinuationRef>;
  continued_in?: Record<string, ContinuationRef[]>;
  origins?: Record<string, OriginPreview>;
  status?: Record<string, { now?: string }>;
  main?: string | null;
};

// How many sends are on their way. The page doesn't reload itself for a new version while one is.
export const sending = { n: 0 };
export async function send(url: string, init: RequestInit) {
  sending.n++;
  try {
    return await (relayRoom ? call(url, init) : fetch(url, init)).catch(() => null);
  } finally {
    sending.n--;
  }
}
// A send that says how far the upload has got (0..1). On this page's own room the browser reports it; through the
// relay the pipe doesn't, so it is just sent. Either way the answer is a Response, or null when it never arrived.
export function sendWithProgress(
  url: string,
  init: RequestInit,
  onUp: (part: number) => void,
): Promise<Response | null> {
  if (relayRoom) return send(url, init);
  sending.n++;
  return new Promise((done) => {
    const x = new XMLHttpRequest();
    x.open(init.method || "GET", url);
    for (const [k, v] of Object.entries((init.headers || {}) as Record<string, string>)) x.setRequestHeader(k, v);
    x.upload.onprogress = (e) => {
      if (e.lengthComputable) onUp(e.loaded / e.total);
    };
    x.upload.onload = () => onUp(1);
    x.onload = () => {
      sending.n--;
      try {
        done(
          new Response(x.responseText, {
            status: x.status,
            headers: { "Content-Type": x.getResponseHeader("Content-Type") || "application/json" },
          }),
        );
      } catch {
        done(null);
      } // a status a Response can't carry (204, 304, outside 200..599): as if no answer came
    };
    x.onerror =
      x.ontimeout =
      x.onabort =
        () => {
          sending.n--;
          done(null);
        };
    x.send(init.body as XMLHttpRequestBodyInit);
  });
}
export async function say(url: string, init: RequestInit): Promise<string | null> {
  const r = await send(url, init);
  if (!r) return "Can't reach the room.";
  if (!r.ok) return ((await r.json().catch(() => ({}))) as { error?: string }).error || "That didn't send.";
  return null;
}
export const sendText = (text: string, thread?: string) =>
  say("/api/messages", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, cid: Math.random().toString(36).slice(2, 12), ...(thread ? { thread } : {}) }),
  }); // a cid: sent twice, it lands once

export type ChatTarget = {
  thread?: string;
  wolt?: string;
  group?: string[];
  session?: string;
  origin?: PageOrigin;
  screen?: Screen;
  continued_from?: string;
};
const enc = encodeURIComponent;
function targetQuery(t: ChatTarget): string {
  if (t.thread) return `&thread=${enc(t.thread)}`;
  if (t.group?.length) return `&group=1${t.group.map((w) => `&wolt=${enc(w)}`).join("")}`;
  const p = [
    t.wolt && `&wolt=${enc(t.wolt)}`,
    t.session && `&session=${enc(t.session)}`,
    t.continued_from && `&continued_from=${enc(t.continued_from)}`,
  ].filter(Boolean);
  if (t.origin?.page) p.push(`&page=${enc(t.origin.page)}&quote=${enc(t.origin.quote || "")}`);
  return p.join("");
}
export async function fetchWoltSessions(wolt: string, earlier = false): Promise<SessionItem[] | null> {
  if (!wolt) return [];
  try {
    const u = `/api/sessions?wolt=${enc(wolt)}${earlier ? "&earlier=1" : ""}`;
    const r = await (relayRoom ? call(u) : fetch(u, { cache: "no-store" }));
    if (!r.ok) return null;
    const d = (await r.json()) as { sessions?: SessionItem[] };
    return Array.isArray(d.sessions) ? d.sessions : [];
  } catch {
    return null;
  }
}
/** The app around the framed chat, as the lodge knows it: null when it may not open the chat, undefined with no answer. */
export async function embedApp(name: string): Promise<EmbedApp | null | undefined> {
  const r = await fetch(`/api/embed-app?app=${enc(name)}`, { cache: "no-store" }).catch(() => null);
  if (r?.status === 404) return null;
  return r?.ok ? ((await r.json().catch(() => undefined)) as EmbedApp | undefined) : undefined;
}
export const postChatMessage = (body: {
  text: string;
  cid: string;
  thread?: string;
  title?: string;
  who?: Record<string, "in" | "paused">;
  group?: boolean;
  session?: string;
  origin?: PageOrigin;
  screen?: Screen;
  continued_from?: string;
}) =>
  send("/api/messages", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
export const postChatFiles = (
  o: ChatTarget & { files: File[]; text: string; cid: string },
  onUp: (p: number) => void,
) =>
  sendWithProgress(
    `/api/files?${o.files.map((f) => `name=${enc(f.name)}&size=${f.size}`).join("&")}&cid=${enc(o.cid)}&text=${enc(o.text)}${o.screen ? `&screen=${enc(JSON.stringify(o.screen))}` : ""}${targetQuery(o)}`,
    { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: new Blob(o.files) },
    onUp,
  );
export const postChatVoice = (
  o: ChatTarget & { blob: Blob; type: string; seconds: number; peaks?: number[]; cid: string },
  onUp: (p: number) => void,
) =>
  sendWithProgress(
    `/api/voice?seconds=${o.seconds}${o.peaks ? `&peaks=${o.peaks.join(",")}` : ""}&cid=${enc(o.cid)}${o.screen ? `&screen=${enc(JSON.stringify(o.screen))}` : ""}${targetQuery(o)}`,
    { method: "POST", headers: { "Content-Type": o.type }, body: o.blob },
    onUp,
  );

const FULL = 500; // the most messages the room puts in one answer

export function useRoom() {
  const [snap] = useState(snapshot);
  const [state, setState] = useState<State>(() =>
    snap
      ? { ...snap.state, cached: true }
      : { title: "shell", me: "", members: { people: [], wolts: [] }, working: {}, seen: {}, tabs: [] },
  );
  const [msgs, setMsgs] = useState<Msg[]>(() => snap?.msgs || []);
  useEffect(() => {
    // remembered a moment after each answer that changed something
    if (relayRoom || !state.lodge || state.cached) return;
    const t = window.setTimeout(() => remember(state, msgs), 800);
    return () => clearTimeout(t);
  }, [state, msgs]);
  const [error, setError] = useState(""),
    [, redraw] = useState(0);
  const [link, setLink] = useState<"live" | "retry" | "down">("retry"); // the page's line to the room, for the dot in the top bar
  const after = useRef(0),
    version = useRef<string | undefined>(undefined),
    motionInitialized = useRef(false);
  const ask = useRef<() => Promise<void>>(() => Promise.resolve()); // ask the room now (pull to refresh): settles once it has answered
  const rx = useRef(0),
    reacted = useRef<Record<string, { who: string; emoji: string }[]>>({}); // reactions: each poll brings only what changed since rx

  useEffect(() => {
    // Through a host that says when something changed (its state answer carries news: true), the page asks only then (and when it reconnects or comes back on
    // screen), with a slow check as a safety net: much less polling while a room is quiet. Elsewhere, every 2 s.
    let stop = false,
      timer = 0,
      busy = false,
      again = false,
      pushes = false,
      failed = false,
      misses = 0;
    const gone = () => setLink("down"),
      back = () => {
        setLink("retry");
        nudge();
      };
    window.addEventListener("offline", gone);
    window.addEventListener("online", back);
    const kick = () => {
      if (busy) again = true;
      else {
        clearTimeout(timer);
        poll();
      }
    };
    const nudge = () => {
      if (isVisible()) kick();
    }; // hidden, nothing is asked: coming back asks at once
    const news = answers();
    let waiting: (() => void)[] = [];
    ask.current = () =>
      new Promise<void>((res) => {
        waiting.push(res);
        kick();
      });
    const off0 = relayRoom ? onRelayNews(nudge) : () => {};
    // a change made from this page (a hat, say) asks the room right away instead of waiting for the next slow poll
    window.addEventListener("room:refresh", kick);
    const off = () => {
      off0();
      window.removeEventListener("room:refresh", kick);
    };
    // hidden: no next poll. Back on screen: ask now
    const unwatch = onVisibility((on) => (on ? kick() : clearTimeout(timer)));
    const next = (ms: number) => {
      const on = isVisible(); // may itself start a poll
      clearTimeout(timer);
      if (on && !busy) timer = window.setTimeout(poll, ms);
    };
    async function poll() {
      if (needsName()) {
        next(500);
        return;
      }
      busy = true; // a guest picks a name first; until then the room has nothing for them
      try {
        const url = `/api/state?after=${after.current}&rx=${rx.current}${isVisible() ? "&here=1" : ""}`;
        const r = await (relayRoom
          ? call(url)
          : fetch(url, {
              cache: "no-store",
              signal: AbortSignal.timeout(8000),
            })) /* a check the phone froze mid-way gives up, so the next one runs */;
        if (r.status === 403) {
          busy = false;
          waiting.splice(0).forEach((f) => f());
          setError("You're not on this room's list.");
          return;
        }
        const s = (await r.json()) as State & { messages: Msg[]; news?: boolean; rx?: number };
        pushes = !!relayRoom && s.news === true; // an older host never sends news: keep asking every 2 s
        // a new version of the page: reload, but not in the middle of recording, typing or sending (it waits, then reloads)
        // (through the relay the page comes from the relay, not the room: the room's version says nothing about it)
        if (!relayRoom && version.current && s.version && s.version !== version.current) {
          if (!document.querySelector("[data-busy]") && !sending.n) return location.reload();
        } else version.current = s.version;
        const { messages, news: _, rx: nextRx, ...rest } = s;
        if (s.reactions && Object.keys(s.reactions).length) {
          reacted.current = { ...reacted.current, ...s.reactions };
          for (const [id, l] of Object.entries(s.reactions)) if (!l.length) delete reacted.current[id];
        }
        if (typeof nextRx === "number") rx.current = nextRx;
        const said = { ...rest, more: messages.length >= FULL }; // more pages are waiting: part of what is new
        const what = news(said);
        if (what === "new") setState({ ...said, reactions: reacted.current });
        else if (what) redraw((n) => n + 1);
        const patches = messages.filter((m) => m.kind === "patch");
        const added = messages.filter(
          (m) => m.kind === "human" || m.kind === "wolt" || (m.kind === "activity" && !!m.activity),
        );
        const motionOptions = {
          initialized: motionInitialized.current,
          visible: isVisible(),
          after: after.current,
          me: s.me,
          now: Date.now() / 1000,
        };
        for (const m of added) if (incomingMotionEligible(m, motionOptions)) markSentMotion(m.cid || m.id);
        motionInitialized.current = true;
        for (const m of added) {
          if (m.file && !m.files) m.files = [m.file]; // older messages carry one file
          for (const f of m.files || []) if (!/^(\/|https?:)/.test(f.url)) f.url = "/" + f.url; // the room gives addresses relative to its root
        }
        for (const m of messages) after.current = Math.max(after.current, m.n);
        // the room hands over at most FULL messages an answer, oldest first: a full answer means more are waiting, so ask
        // again at once. Waiting for the next poll made a freshly opened page take 2 s per 500 messages to reach today.
        if (messages.length >= FULL) again = true;
        if (messages.length) {
          setMsgs((old) => {
            // the room's copy of a voice note replaces the one shown while sending, keeping the recording already loaded
            const real = new Map(added.filter((m) => m.cid).map((m) => [m.cid, m]));
            const kept = old.filter((m) => {
              const r = (m.pending || m.failed) && m.cid ? real.get(m.cid) : undefined;
              if (r) r.localUrl = m.localUrl;
              return !r;
            });
            const have = new Set(kept.map((m) => m.id)); // your own text is already shown from when you sent it
            // in the room's order, whatever order they reached this phone in (a message still sending sits last)
            const all = [...kept, ...added.filter((m) => !have.has(m.id))].sort((a, b) => a.n - b.n);
            for (const p of patches) {
              const target = all.findIndex((m) => m.id === p.of);
              if (target >= 0) all[target] = applyPatch(all[target], p);
            }
            return patches.length ? all.map((m) => ({ ...m })) : all;
          });
        }
        setError("");
        failed = false;
        misses = 0;
        setLink(navigator.onLine === false ? "down" : "live");
      } catch {
        setError("Can't reach the room, trying again…");
        failed = true;
        setLink(++misses >= 3 || navigator.onLine === false ? "down" : "retry");
      }
      busy = false;
      if (!again) {
        const w = waiting;
        waiting = [];
        w.forEach((f) => f());
      }
      if (stop) return;
      if (again) {
        again = false;
        return kick();
      } // news while asking: what came back may already be old
      next(pushes && !failed ? 30000 : 2000); // after a failed fetch, try again soon
    }
    poll();
    return () => {
      stop = true;
      clearTimeout(timer);
      off();
      unwatch();
      window.removeEventListener("offline", gone);
      window.removeEventListener("online", back);
    };
  }, []);

  const person = (email?: string): Person =>
    state.members.people.find((p) => p.email === email) || { email: email || "", name: email || "?", color: "#8a6a52" };
  const refresh = useCallback(() => ask.current(), []);
  return { state, msgs, setMsgs, error, setError, person, after, link, refresh };
}
