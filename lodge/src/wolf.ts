// Wolves: a wolt's scheduled wake-ups. The lodge is the only truth (the wolf API, through the connector's
// /api/wolves calls); this file only reads and posts back. Words in the API's own voice, ported from classic's
// wolves.js (the sentence editor, the schedule <-> pills shapes, "lodge time" formatting), as pure functions.

export type NotifyChannel = "telegram" | "slack";
export type WolfCron = {
  wolt: string;
  name: string;
  schedule: string | null; // cron syntax, e.g. "0 9 * * 1-5"; exactly one of schedule/at is set
  at: string | null; // "YYYY-MM-DDTHH:MM", a one-off
  prompt: string;
  notify: NotifyChannel | null;
  next_run: string | null; // ISO, with offset
  last_run: string | null; // ISO, with offset
  error?: string | null;
};
export type WolvesData = {
  tz: string;
  channels: NotifyChannel[];
  crons: WolfCron[];
  errors: { wolt: string; error: string }[];
};
export type WolfFire = { wolt: string; name: string; ts: string; link: string | null; manual: boolean }; // ts: naive, lodge-local
export type WolfEdit = {
  schedule?: string;
  at?: string;
  prompt?: string;
  notify?: NotifyChannel | "";
  catch_up?: boolean;
};
export type WolfResult = { ok: boolean; cron?: WolfCron; error?: string };

async function asJson(
  r: Response | null,
): Promise<{ error?: string; cron?: WolfCron; session?: string; url?: string }> {
  if (!r) return { error: "Couldn't reach the lodge. Try again." };
  const d = await r.json().catch(() => ({}));
  return r.ok ? d : { error: d.error || "The lodge couldn't do that." };
}

export async function fetchWolves(): Promise<WolvesData | null> {
  const r = await fetch("/api/wolves").catch(() => null);
  if (!r?.ok) return null;
  return r.json().catch(() => null);
}

export async function fetchWolfFires(limit = 50): Promise<WolfFire[] | null> {
  const r = await fetch(`/api/wolves/fires?limit=${limit}`).catch(() => null);
  if (!r?.ok) return null;
  return r
    .json()
    .then((d) => d.fires || [])
    .catch(() => null);
}

const post = (url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(
    () => null,
  );

// `name` restores one just removed (undo); left out, the lodge makes one from the prompt.
export async function addWolf(wolt: string, body: WolfEdit, name?: string): Promise<WolfResult> {
  const d = await asJson(await post("/api/wolves/add", { wolt, ...body, ...(name ? { name } : {}) }));
  return d.error ? { ok: false, error: d.error } : { ok: true, cron: d.cron };
}

export async function editWolf(wolt: string, name: string, body: WolfEdit, moveTo?: string): Promise<WolfResult> {
  const d = await asJson(
    await post("/api/wolves/edit", { wolt, name, ...body, ...(moveTo ? { move_to: moveTo } : {}) }),
  );
  return d.error ? { ok: false, error: d.error } : { ok: true, cron: d.cron };
}

export async function removeWolf(wolt: string, name: string): Promise<{ ok: boolean; error?: string }> {
  const d = await asJson(await post("/api/wolves/remove", { wolt, name }));
  return d.error ? { ok: false, error: d.error } : { ok: true };
}

export async function fireWolf(
  wolt: string,
  name: string,
): Promise<{ ok: boolean; session?: string; url?: string; error?: string }> {
  const d = await asJson(await post("/api/wolves/fire", { wolt, name }));
  return d.error ? { ok: false, error: d.error } : { ok: true, session: d.session, url: d.url };
}

// ---------- schedule <-> pills (classic's wolves.js, kept word for word where the shape allows) ----------

export type Repeat = "once" | "daily" | "weekdays" | "days" | "monthly" | "custom";
export type Pills = { repeat: Repeat; time: string; days: number[]; dom: number; date: string; custom: string };

function tomorrowDate(): string {
  const t = new Date(Date.now() + 86400e3);
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
}

export function toPills(c: { schedule?: string | null; at?: string | null }): Pills {
  const base: Pills = { repeat: "daily", time: "09:00", days: [1], dom: 1, date: tomorrowDate(), custom: "" };
  if (c.at) {
    const [d, t] = c.at.split("T");
    return { ...base, repeat: "once", date: d, time: (t || "09:00").slice(0, 5) };
  }
  const f = String(c.schedule || "")
    .trim()
    .split(/\s+/);
  const num = (x: string) => /^\d+$/.test(x);
  if (f.length === 5 && num(f[0]) && num(f[1]) && +f[0] < 60 && +f[1] < 24 && f[3] === "*") {
    const [mi, h, dom, , dw] = f;
    const time = `${String(+h).padStart(2, "0")}:${String(+mi).padStart(2, "0")}`;
    if (dom === "*" && dw === "*") return { ...base, repeat: "daily", time };
    if (dom === "*" && dw === "1-5") return { ...base, repeat: "weekdays", time };
    if (dom === "*" && /^[0-7](,[0-7])*$/.test(dw))
      return { ...base, repeat: "days", time, days: [...new Set(dw.split(",").map((x) => +x % 7))].sort() };
    if (num(dom) && +dom >= 1 && +dom <= 28 && dw === "*") return { ...base, repeat: "monthly", time, dom: +dom };
  }
  return { ...base, repeat: "custom", custom: c.schedule || "" };
}

export function fromPills(p: Pills): { schedule?: string; at?: string } {
  const [h, m] = p.time.split(":").map(Number);
  if (p.repeat === "once") return { at: `${p.date}T${p.time}` };
  if (p.repeat === "custom") return { schedule: p.custom };
  if (p.repeat === "daily") return { schedule: `${m} ${h} * * *` };
  if (p.repeat === "weekdays") return { schedule: `${m} ${h} * * 1-5` };
  if (p.repeat === "monthly") return { schedule: `${m} ${h} ${p.dom} * *` };
  return { schedule: `${m} ${h} * * ${[...p.days].sort().join(",")}` };
}

const DAY3 = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const DAY1 = ["S", "M", "T", "W", "T", "F", "S"];
export const ord = (n: number) =>
  `${n}${n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th"}`;

// The cron's sentence, read-only, for a list row: "Every weekday at 9:00am". A one-off or a custom schedule says so.
// `tz` (the lodge's own zone) turns a one-off's date into "Tue, Jan 20" — without it, the bare "2026-01-20".
export function scheduleWords(c: { schedule?: string | null; at?: string | null }, tz?: string): string {
  const p = toPills(c);
  const time12 = (() => {
    const [h, m] = p.time.split(":").map(Number);
    const hour = h % 12 || 12;
    return `${hour}:${String(m).padStart(2, "0")}${h < 12 ? "am" : "pm"}`;
  })();
  if (p.repeat === "once") {
    const day = c.at && tz ? dayLabel(localEpoch(c.at, tz), tz) : p.date;
    return `Once, on ${day} at ${time12}`;
  }
  if (p.repeat === "custom") return `On a custom schedule (${p.custom || c.schedule || ""})`;
  if (p.repeat === "daily") return `Every day at ${time12}`;
  if (p.repeat === "weekdays") return `Every weekday at ${time12}`;
  if (p.repeat === "monthly") return `Every month on the ${ord(p.dom)} at ${time12}`;
  const days = [...p.days].sort((a, b) => a - b).map((d) => DAY3[d]);
  return `Every week on ${days.join(", ")} at ${time12}`;
}

// ---------- lodge time: a wolf runs on the clock of the machine the lodge runs on, not the viewer's own ----------

function partsAt(t: number, tz: string) {
  const o: Record<string, string> = {};
  for (const p of new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    hourCycle: "h23",
    year: "numeric",
    month: "numeric",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
  }).formatToParts(new Date(t)))
    o[p.type] = p.value;
  return { y: +o.year, mo: +o.month, d: +o.day, h: +o.hour % 24, mi: +o.minute };
}
function offsetAt(t: number, tz: string): number {
  const p = partsAt(t, tz);
  return Date.UTC(p.y, p.mo - 1, p.d, p.h, p.mi) - Math.floor(t / 60000) * 60000;
}
function wallToEpoch(y: number, mo: number, d: number, h: number, mi: number, tz: string): number {
  const g = Date.UTC(y, mo - 1, d, h, mi);
  return g - offsetAt(g - offsetAt(g, tz), tz);
}
// A naive "YYYY-MM-DDTHH:MM..." (the fire journal's `ts`, always lodge-local) as the epoch it names in `tz`.
export function localEpoch(stamp: string, tz: string): number {
  const m = String(stamp || "").match(/^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/);
  return m ? wallToEpoch(+m[1], +m[2], +m[3], +m[4], +m[5], tz) : Number.NaN;
}

// "Tue, Jan 20" for an epoch, in a given zone.
function dayLabel(t: number, tz: string): string {
  return new Intl.DateTimeFormat("en-US", { timeZone: tz, weekday: "short", month: "short", day: "numeric" }).format(
    new Date(t),
  );
}

// An instant (an ISO string with its own offset, or a lodge-local epoch) in the lodge's own words: "today at 3:00 PM".
export function friendlyWhen(when: string | number, tz: string): string {
  const t = typeof when === "number" ? when : Date.parse(when);
  if (Number.isNaN(t)) return "";
  const dayFmt = new Intl.DateTimeFormat("en-US", { timeZone: tz, year: "numeric", month: "numeric", day: "numeric" });
  const sameDay = (a: number, b: number) => dayFmt.format(new Date(a)) === dayFmt.format(new Date(b));
  const now = Date.now();
  const label = sameDay(t, now) ? "today" : sameDay(t, now + 86400e3) ? "tomorrow" : dayLabel(t, tz);
  const time = new Intl.DateTimeFormat("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" }).format(
    new Date(t),
  );
  return `${label} at ${time}`;
}

// What the page can tell before asking the lodge; the server's own sentence comes back on refusal otherwise.
export function wolfProblem(wolt: string, prompt: string, p: Pills): string {
  if (!wolt) return "Choose which wolt to wake up.";
  if (!prompt.trim()) return "Tell the wolt what to do when it wakes up.";
  if (p.repeat === "days" && !p.days.length) return "Keep at least one day.";
  if (p.repeat !== "custom" && p.repeat !== "once" && !/^\d\d:\d\d$/.test(p.time)) return "Pick a time.";
  if (p.repeat === "once" && !/^\d{4}-\d\d-\d\d$/.test(p.date)) return "Pick a date.";
  if (p.repeat === "once" && !/^\d\d:\d\d$/.test(p.time)) return "Pick a time.";
  return "";
}
