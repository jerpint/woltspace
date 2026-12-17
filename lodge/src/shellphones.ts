import { send } from "./room";
export type Shortcut = {
  host: string;
  paired: boolean;
  slug: string;
  alerts: boolean;
  available: boolean;
  unread: boolean;
};
export async function changeShellphone(slug: string, action: "on" | "off" | "forget" | "seen") {
  const r = await send("/api/shellphones", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug, action }),
    keepalive: true,
  });
  if (!r?.ok) throw Error("Could not update this room");
}

export async function revokeRoom(slug: string) {
  const r = await send("/api/shellphones/native", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug, call: { op: "revoke" } }),
  });
  if (!r?.ok) throw Error();
  if (!(await r.json()).remote) alert("Disconnected locally. Room key removal was not confirmed.");
}

export async function pairRoom(slug: string, action: "start" | "check") {
  const r = await send("/api/shellphones/pair", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug, action }),
  });
  if (!r?.ok)
    throw Error(
      r?.status === 410
        ? "Code expired. Request another."
        : r?.status === 409
          ? "A Lodge is already connected. Check Connected Lodges in the room."
          : r?.status === 429
            ? "Wait a minute before trying again."
            : "Couldn’t verify this room. Try again.",
    );
  return r.json();
}

import type { Msg } from "./room";
type SharedCall =
  | { op: "read"; after: number }
  | { op: "get"; id: string; index: number }
  | { op: "send"; cid: string; thread: string; text: string; name: string; file: string };
export async function sharedCall(slug: string, call: SharedCall, signal: AbortSignal) {
  const r = await send("/api/shellphones/native", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ slug, call }),
    signal,
  });
  if (!r?.ok) throw Error(r?.status === 401 ? "disconnected" : "unavailable");
  return r.json();
}
export const roomId = (x: unknown): x is string => typeof x === "string" && /^[a-f0-9]{32}$/.test(x);
export function sharedMessages(batch: unknown, after: number): Msg[] {
  if (!Array.isArray(batch) || batch.length > 40) throw Error();
  return batch.map((m) => {
    if (
      !roomId(m.id) ||
      !Number.isSafeInteger(m.n) ||
      m.n <= after ||
      !Number.isFinite(m.at) ||
      typeof m.mine !== "boolean" ||
      typeof m.author !== "string" ||
      typeof m.text !== "string" ||
      m.text.length > 8000 ||
      !(m.thread === "" || roomId(m.thread)) ||
      !Array.isArray(m.files) ||
      m.files.length > 10
    )
      throw Error();
    after = m.n;
    return {
      kind: "human",
      id: m.id,
      n: m.n,
      at: m.at,
      email: m.mine ? "self" : `shared:${m.author.slice(0, 100)}`,
      text: m.text,
      thread: m.thread,
      files: m.files.map((f: { name: string; size: number }, index: number) => {
        if (typeof f.name !== "string" || !Number.isSafeInteger(f.size) || f.size < 0) throw Error();
        return { name: f.name.slice(0, 255), size: f.size, type: "", url: `shared:${m.id}:${index}` };
      }),
    };
  });
}
export async function encodeUpload(file?: File) {
  if (!file) return "";
  const bytes = new Uint8Array(await file.arrayBuffer());
  let encoded = "";
  for (let i = 0; i < bytes.length; i += 24576) encoded += btoa(String.fromCharCode(...bytes.subarray(i, i + 24576)));
  return encoded;
}
