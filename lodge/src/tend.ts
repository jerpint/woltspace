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

// The lodge's inbox (LodgeInbox.tsx): the mail waiting for its wolts. Reading only.
export type InboxWolt = {
  wolt: string;
  from_you: number;
  from_agents: number;
  being_read: number;
  held: number; // claimed by a reader that is gone
  oldest: number | null; // when the oldest waiting message was sent, in seconds
};
export type InboxMessage = { seq: number; sender: string; human: boolean; state: string; at: number; text: string };
export type LodgeInboxData = {
  off: boolean; // the lodge keeps no inbox
  now?: number;
  wolts: InboxWolt[];
  messages: InboxMessage[];
  next: string | null; // pass as `before` for the page after this one
};
export async function fetchLodgeInbox(wolt = "", before = ""): Promise<LodgeInboxData | null> {
  try {
    const q = new URLSearchParams({ ...(wolt ? { wolt } : {}), ...(before ? { before } : {}) });
    const r = await fetch(`/api/lodge/inbox?${q}`, { cache: "no-store" });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}
