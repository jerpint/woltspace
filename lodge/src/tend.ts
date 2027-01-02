// Tending a wolt from its card: the engines it can run on, its settings and its memory. A data file like room.ts
// and wolf.ts: the calls live here, the card's parts (WoltSettings.tsx) only draw.
import { send } from "./room";

export type Harness = {
  id: string;
  label: string;
  emoji: string;
  icon: string;
  freeform_model: boolean;
  experimental: boolean;
  catalog: { id: string; label: string }[];
  models: Partial<Record<"raccoon" | "beaver" | "otter", string>>;
};
export async function fetchHarnesses(): Promise<{ default: string; harnesses: Harness[] } | null> {
  try {
    const r = await fetch("/api/harnesses");
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
export type WoltMemory = {
  identity: string;
  context: string;
  context_lines: number;
  learnings: string;
  learnings_lines: number;
  archive: string[];
};
export async function fetchWoltMemory(wolt: string): Promise<WoltMemory | null> {
  try {
    const r = await fetch(`/api/wolt/memory?wolt=${encodeURIComponent(wolt)}`);
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
export type WoltSettingsPatch = { display_name?: string; harness?: string; model?: string };
export type WoltSettingsSaved = {
  ok: true;
  display_name: string;
  harness: string;
  model: string;
  applies: string;
  note: string;
};
export async function saveWoltSettings(
  wolt: string,
  settings: WoltSettingsPatch,
): Promise<WoltSettingsSaved | { error: string }> {
  const r = await send("/api/wolts/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt, settings }),
  });
  if (!r) return { error: "Can't reach the room." };
  const data = await r.json().catch(() => ({}));
  return r.ok ? data : { error: data.error || "That didn't save." };
}

// "Say hi" on a new lodge's welcome card: the lodge starts a session with the wolt (it opens the conversation itself,
// nothing is typed for you), as classic's button did. The session's name and the chat the lodge kept for it (empty
// when the lodge didn't answer).
// a wolt opened with no chat while a session of it runs (started some other way): the lodge keeps it a chat joined to
// that session. Empty when none runs.
export async function joinRunning(wolt: string): Promise<{ session: string; thread: string }> {
  const r = await send("/api/wolts/join", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt }),
  });
  const d = r?.ok ? ((await r.json().catch(() => ({}))) as { session?: string; thread?: string }) : {};
  return { session: d.session || "", thread: d.thread || "" };
}

export async function sayHello(wolt: string): Promise<{ session: string; thread: string }> {
  const r = await send("/api/wolts/hello", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ wolt }),
  });
  const d = r?.ok ? ((await r.json().catch(() => ({}))) as { session?: string; thread?: string }) : {};
  return { session: d.session || "", thread: d.thread || "" };
}

// Makes a wolt and starts its first session. A harness or model left "" is not sent: the wolt follows the lodge's own.
export async function makeWolt(
  name: string,
  creature: string,
  engine: { harness: string; model: string },
): Promise<{ wolt: string; session: string; thread: string } | { error: string }> {
  const r = await send("/api/wolts/new", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      creature,
      ...(engine.harness ? { harness: engine.harness } : {}),
      ...(engine.model ? { model: engine.model } : {}),
    }),
  });
  if (!r) return { error: "Couldn't reach the lodge. Try again." };
  const d = await r.json().catch(() => null);
  if (!r.ok || !d) return { error: d?.error || "The lodge couldn't make it." };
  return { wolt: d.wolt || name, session: d.session || "", thread: d.thread || "" };
}

// The lodge's own settings (LodgeSettings.tsx): the default engine, the model each size of wolt starts on, how long
// an idle session stays up, and the lodge's flags, to read.
export type LodgeHarness = Harness & { tier_picker: boolean };
export type LodgeFlag = { title: string; flag: string; state: string; source: string; note: string };
export type LodgeSettingsData = {
  default: string;
  harnesses: LodgeHarness[];
  idle_timeout_seconds: number | null; // null: an idle session is never closed
  flags: LodgeFlag[] | null; // null: the lodge could not report them
};
export type LodgeSettingsPatch =
  | { harness: string }
  | { tier: { harness: string; size: "raccoon" | "beaver" | "otter"; model: string } }
  | { idle_timeout_seconds: number | null };
export async function fetchLodgeSettings(): Promise<LodgeSettingsData | null> {
  try {
    const r = await fetch("/api/lodge/settings");
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
export async function saveLodgeSetting(settings: LodgeSettingsPatch): Promise<{ ok: true } | { error: string }> {
  const r = await send("/api/lodge/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings }),
  });
  if (!r) return { error: "Can't reach the lodge." };
  const data = await r.json().catch(() => ({}));
  return r.ok ? { ok: true } : { error: data.error || "That didn't save." };
}

// The lodge's connectors (LodgeConnectors.tsx): its address, and the chat apps and other connectors it runs.
export type LodgeConnector = { name: string; enabled: boolean; state: string; error: string };
export type LodgeConnectorsData = {
  address: { mode: string; url: string }; // mode: "off", "quick" (a temporary address) or "named" (a permanent one)
  connectors: LodgeConnector[];
};
export async function fetchLodgeConnectors(): Promise<LodgeConnectorsData | null> {
  try {
    const r = await fetch("/api/lodge/connectors");
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
// The connector this page talks through cannot answer for its own restart: an error then says nothing.
export async function restartLodgeConnector(name: string): Promise<{ ok: true } | { error: string }> {
  const r = await send("/api/lodge/connectors/restart", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!r) return { error: "Can't reach the lodge." };
  const data = await r.json().catch(() => ({}));
  return r.ok ? { ok: true } : { error: data.error || "That didn't restart." };
}

// The lodge's teams (LodgeTeams.tsx). These three are the lodge's own calls, answered by its server and not by
// the page's connector: who may read a room or change a team is the lodge's decision, made on the request itself.
export type TeamMember = { wolt: string; role: "lead" | "member"; mailbox_id?: number };
export type Team = { team_id: number; name: string; lead: string | null; members?: TeamMember[] };
export type TeamSettings = {
  team: { team_id: number; name: string; lead: number | null; members: Required<TeamMember>[] } | null;
  options: { mailbox_id: number; wolt: string }[]; // the wolts a team may name
};
export type TeamMode = "quiet" | "lead" | "selected" | "team";
export type TeamPost = {
  id: number;
  parent_id: number | null;
  created_at: number;
  author: string;
  source: string;
  text: string;
  mode: TeamMode;
  queued: number;
  received?: string[];
};
export type TeamRoom = { posts: TeamPost[]; members: Required<TeamMember>[] };
export type TeamPostBody = {
  team_id: number;
  submission_id: string; // 32 hex: the same one again is the same post, never a second
  text: string;
  mode: TeamMode;
  parent_id: number | null;
  selected: number[];
};
// what came back: the answer, or the status it was refused with (0: no answer at all) and what the lodge said
export type TeamAnswer<T> = { ok: true; data: T } | { ok: false; status: number; detail: Record<string, unknown> };
async function teams<T>(url: string, body?: unknown): Promise<TeamAnswer<T>> {
  try {
    const r = await fetch(url, {
      cache: "no-store",
      redirect: "error",
      ...(body === undefined
        ? {}
        : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });
    const data = await r.json().catch(() => ({}));
    return r.ok ? { ok: true, data } : { ok: false, status: r.status, detail: data };
  } catch {
    return { ok: false, status: 0, detail: {} };
  }
}
export const fetchTeams = () => teams<{ teams: Team[] }>("/api/teams/directory");
export const fetchTeamSettings = (id?: number) =>
  teams<TeamSettings>(id ? `/api/teams/settings?team_id=${id}` : "/api/teams/settings");
export const saveTeam = (body: { team_id?: number; name: string; lead: number; members: number[] }) =>
  teams<TeamSettings>("/api/teams/settings", body);
export const fetchTeamRoom = (id: number) => teams<TeamRoom>(`/api/teams/room?team_id=${id}`);
export const postToTeam = (body: TeamPostBody) => teams<{ post: TeamPost }>("/api/teams/room", body);

// what a wolt wrote in its wolt/lodge-theme.txt, already checked by the connector: only safe values come out
export async function fetchWoltTheme(wolt: string): Promise<{ vars: Record<string, string> } | null> {
  if (!wolt) return null;
  try {
    const r = await send(`/api/wolt/theme?wolt=${encodeURIComponent(wolt)}`, { cache: "no-store" });
    if (!r?.ok) return null;
    const d = (await r.json()) as { vars?: Record<string, string> };
    return d.vars ? { vars: d.vars } : null;
  } catch {
    return null;
  }
}
