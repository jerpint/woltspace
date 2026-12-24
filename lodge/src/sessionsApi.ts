// Typed helpers for lodge-wide /api/sessions endpoints, layered over room.ts's send() / say().
import { say, send } from "./room";

export type SessionMeta = {
  status?: string;
  openable?: boolean;
  harness?: string;
  model?: string;
  title?: string;
};

export type ContinuationRef = {
  thread: string;
  session?: string;
};

export type LodgeSession = {
  name: string;
  wolt: string;
  title: string;
  summary: string;
  at: number;
  terminal: string;
  harness?: string;
  model?: string;
  chat?: string; // linked 1:1 phone chat thread id; omitted for unlinked sessions
  group?: string; // parent group thread id when this session holds a group seat
  groups?: string[]; // all parent group thread ids this session holds a seat in
  status?: string;
  openable?: boolean;
  adapter?: string;
  engine?: string;
};

export type OpenSessionResult =
  { ok: true; thread: string; wolt: string; session: string; created: boolean } | { error: string };

export type NewSessionResult =
  { ok: true; thread: string; wolt: string; session: string; continued_from?: string } | { error: string };

export async function fetchSessions(opts: { wolt?: string; earlier?: boolean } = {}): Promise<LodgeSession[] | null> {
  const qs = new URLSearchParams();
  if (opts.wolt) qs.set("wolt", opts.wolt);
  if (opts.earlier) qs.set("earlier", "1");
  const url = qs.size ? `/api/sessions?${qs}` : "/api/sessions";
  const r = await send(url, { method: "GET", cache: "no-store" });
  if (!r?.ok) return null;
  const data = (await r.json().catch(() => null)) as { sessions?: LodgeSession[] } | null;
  return Array.isArray(data?.sessions) ? data.sessions : null;
}

export async function openSessionChat(name: string, wolt?: string): Promise<OpenSessionResult> {
  const r = await send("/api/sessions/open", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, ...(wolt ? { wolt } : {}) }),
  });
  if (!r) return { error: "Can't reach the lodge." };
  const data = (await r.json().catch(() => ({}))) as Partial<OpenSessionResult> & { error?: string };
  if (r.ok && "thread" in data && typeof data.thread === "string" && data.thread) {
    return {
      ok: true,
      thread: data.thread,
      wolt: typeof data.wolt === "string" ? data.wolt : wolt || "",
      session: typeof data.session === "string" ? data.session : name,
      created: Boolean(data.created),
    };
  }
  return { error: data.error || "Couldn't open that session." };
}

export async function newSessionChat(opts: {
  wolt?: string;
  thread?: string;
  harness?: string;
  model?: string;
}): Promise<NewSessionResult> {
  const r = await send("/api/sessions/new", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...(opts.wolt ? { wolt: opts.wolt } : {}),
      ...(opts.thread ? { thread: opts.thread } : {}),
      ...(opts.harness ? { harness: opts.harness } : {}),
      ...(opts.model ? { model: opts.model } : {}),
    }),
  });
  if (!r) return { error: "Can't reach the lodge." };
  const data = (await r.json().catch(() => ({}))) as Partial<NewSessionResult> & { error?: string };
  if (r.ok && "thread" in data && typeof data.thread === "string" && data.thread) {
    return {
      ok: true,
      thread: data.thread,
      wolt: typeof data.wolt === "string" ? data.wolt : opts.wolt || "",
      session: typeof data.session === "string" ? data.session : "",
      ...(typeof data.continued_from === "string" && data.continued_from
        ? { continued_from: data.continued_from }
        : {}),
    };
  }
  return { error: data.error || "Couldn't start a new session." };
}

export const stopLodgeSession = (wolt: string, name: string) =>
  say("/api/sessions/stop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt, name }),
  });

// A group chat's wolts: pause one there (it is skipped unless you name it), bring it back, add another.
export const pauseGroupWolt = (thread: string, wolt: string, paused: boolean) =>
  say("/api/groups/pause", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ thread, wolt, paused }),
  });

export const addGroupWolt = (thread: string, wolt: string) =>
  say("/api/groups/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ thread, wolt }),
  });

export const resumeLodgeSession = (wolt: string, name: string) =>
  say("/api/sessions/resume", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt, name }),
  });
