// Typed helpers for lodge-wide /api/sessions endpoints, layered over room.ts's send() / say().
import { say, send } from "./room";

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
};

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

export const stopLodgeSession = (wolt: string, name: string) =>
  say("/api/sessions/stop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt, name }),
  });

export const resumeLodgeSession = (wolt: string, name: string) =>
  say("/api/sessions/resume", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt, name }),
  });
