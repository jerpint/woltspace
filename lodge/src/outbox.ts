// What you sent that the room doesn't have yet (voice notes, typed messages, pictures and files), kept on this phone
// until the room says it has it. No connection, a closed app or a reload never loses it: it waits here and goes by
// itself when the room can be reached again, and only for the person who sent it.
import type { FileInfo, Msg, PageOrigin } from "./room";

export type Outgoing = {
  cid: string;
  owner: string;
  blob: Blob;
  type: string;
  seconds: number;
  peaks?: number[];
  thread?: string;
  wolt?: string;
  group?: string[];
  session?: string;
  origin?: PageOrigin;
  continued_from?: string;
  at: number;
  refused?: boolean; // the room said no to it: it stays, but only a tap sends it again
};

function db(): Promise<IDBDatabase> {
  return new Promise((ok, no) => {
    const r = indexedDB.open("shellphone", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("outbox", { keyPath: "cid" });
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
}
async function store<T>(mode: IDBTransactionMode, act: (s: IDBObjectStore) => IDBRequest<T>): Promise<T | undefined> {
  try {
    const d = await db();
    return await new Promise<T>((ok, no) => {
      const r = act(d.transaction("outbox", mode).objectStore("outbox"));
      r.onsuccess = () => ok(r.result);
      r.onerror = () => no(r.error);
    });
  } catch {
    return undefined;
  } // private mode or no storage: sending still works, only the keeping doesn't
}
// A typed message that is waiting. `who`, `title` and `group` are there when it is the first message of a new chat.
export type KeptTyped = {
  cid: string;
  owner: string;
  text: string;
  thread?: string;
  title?: string;
  who?: Record<string, "in" | "paused">;
  group?: boolean;
  session?: string;
  origin?: PageOrigin;
  continued_from?: string;
  at: number;
  refused?: boolean; // the room said no to it: it stays, but only a tap sends it again
};
// Pictures and files that are waiting, with the words sent along.
export type KeptFiles = {
  cid: string;
  owner: string;
  files: File[];
  text: string;
  thread?: string;
  wolt?: string;
  group?: string[];
  session?: string;
  origin?: PageOrigin;
  continued_from?: string;
  at: number;
  refused?: boolean; // the room said no to it: it stays, but only a tap sends it again
};
export type Kept = Outgoing | KeptTyped | KeptFiles;

// The room's answer to a send, as the queue reads it. "wait": it never got to the room (no connection, or what stands
// in front of the room says the room can't be reached or is too busy), so it goes again later by itself.
// "refused": the room itself said no or broke on it (a plain 500 too), so only a tap sends it again.
export type Verdict = "sent" | "wait" | "refused";
const UNREACHED = new Set([408, 429, 502, 503, 504]);
export const verdict = (r: { ok: boolean; status: number } | null): Verdict =>
  !r ? "wait" : r.ok ? "sent" : UNREACHED.has(r.status) || (r.status >= 520 && r.status <= 530) ? "wait" : "refused";

// What the phone gave back from its storage can be sent as it is: its files are still files.
export const whole = (o: Kept): boolean =>
  !("files" in o) ||
  (o.files.length > 0 && o.files.every((f) => typeof f?.name === "string" && typeof f.size === "number"));

// Its type as the room says it (the extension), and an address on this phone to show it from.
export const localFiles = (list: File[], url: (f: File) => string): FileInfo[] =>
  list.map((f) => ({
    name: f.name,
    type: (f.name.match(/\.([a-z0-9]{1,8})$/i)?.[1] || f.type.split("/")[1] || "").toLowerCase(),
    size: f.size,
    url: url(f),
  }));

// A waiting item as the chat shows it after a reload: not sent, and sending again by itself when it can
// (or, when the room refused it, on a tap).
export function waitingMsg(o: Kept, n: number, url: (b: Blob) => string): Msg {
  const to = "blob" in o || "files" in o ? (o.group?.length ? o.group : o.wolt ? [o.wolt] : undefined) : undefined;
  const picked = "who" in o && o.who ? Object.keys(o.who).filter((w) => o.who?.[w] === "in") : [];
  const base: Msg = {
    id: o.cid,
    cid: o.cid,
    n,
    at: o.at,
    kind: "human",
    email: o.owner,
    text: "blob" in o ? "" : o.text,
    failed: true,
    queued: !o.refused,
    thread: o.thread,
    ...(to?.length ? { to } : picked.length ? { to: picked } : {}),
    ...(o.session ? { session: o.session } : {}),
    ...(o.origin ? { origin: o.origin } : {}),
  };
  if ("blob" in o)
    return {
      ...base,
      audio: "local",
      localUrl: url(o.blob),
      seconds: o.seconds,
      ...(o.peaks ? { peaks: o.peaks } : {}),
    };
  if ("files" in o) return { ...base, files: localFiles(o.files, url) };
  return { ...base, ...("title" in o && o.title ? { title: o.title } : {}) };
}

// Send what is waiting, oldest first and one at a time, so a chat gets your messages in the order you wrote them.
// It stops at the first one that has to wait: the room can't be reached, so the rest would only fail too.
// One run at a time; a second ask while one runs is dropped (the next tick asks again).
let flushing = false;
export async function flush(cids: string[], sendOne: (cid: string) => Promise<Verdict>): Promise<Verdict[]> {
  if (flushing) return [];
  flushing = true;
  const done: Verdict[] = [];
  try {
    for (const cid of cids) {
      const v = await sendOne(cid).catch((): Verdict => "wait");
      done.push(v);
      if (v === "wait") break;
    }
  } finally {
    flushing = false;
  }
  return done;
}

export const keep = (o: Kept) => store("readwrite", (s) => s.put(o));
export const drop = (cid: string) => store("readwrite", (s) => s.delete(cid));
export const waiting = async () =>
  (((await store("readonly", (s) => s.getAll())) || []) as Kept[]).sort((a, b) => a.at - b.at);
