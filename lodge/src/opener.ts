// Where something opens, decided in one place. Every way into a chat, a page a wolt sent, its site, its terminal or
// the lodge map asks place() here, given the layout and where the ask came from, and gets back where it goes: a dock
// tab, a chat's side, a terminal framed in its chat, a sheet, an overlay, a browser tab of its own.
// Nothing here draws or stores: App.tsx and Dock.tsx do what the answer says. Pure, so tests/opener.test.mjs reads
// the whole table.
import { chatTerminal } from "./chatTerminal";
import type { Msg } from "./room";

// the four layouts App.tsx picks between (web/README.md "Layouts")
export type Layout = "dock" | "medium" | "phone" | "alone";
export const DOCK_MIN = 1100,
  MEDIUM_MIN = 900;
export const layoutOf = (width: number, pageAlone = false): Layout =>
  pageAlone ? "alone" : width >= DOCK_MIN ? "dock" : width >= MEDIUM_MIN ? "medium" : "phone";

export type Surface =
  | { kind: "chat"; thread: string }
  | { kind: "page"; id: string; thread?: string }
  | { kind: "site"; wolt: string; thread?: string }
  | { kind: "terminal"; wolt: string; thread: string }
  | { kind: "map" };

// where the ask came from: a tap in a chat, the tray (or the dock chat's side), the map, the ⌘K palette,
// a / command or the ⚡ tray's buttons, a wolt's card, the chat list
export type From = "chat" | "tray" | "map" | "palette" | "command" | "card" | "list";

export type Place =
  | { at: "tab"; id: string; beside: boolean } // a dock tab; beside: next to the chat in use, not among the chats
  | { at: "side"; thread: string; key: string } // the dock chat's own side: "site" or "p:" + a page id
  | { at: "face"; thread: string; url: string; in: "tab" | "popup" } // a terminal framed as its chat's other face
  | { at: "pane"; thread: string } // the chat itself, in the medium and phone layouts
  | { at: "popup"; thread: string } // a chat over the lodge map, the map staying
  | { at: "sheet"; key: string } // the tray as a sheet over the chat: "site" or "p:" + id
  | { at: "overlay"; url?: string } // over the whole page until closed (url: a terminal framed there)
  | { at: "window"; url: string } // a browser tab of its own
  | { at: "none"; why: string };

export type Facts = {
  layout: Layout;
  from: From;
  oneWolt?: boolean; // the chat it is asked from is with one wolt (a group has no side)
  trayOpen?: boolean; // medium and phone: the tray sheet is already out
  terminal?: { link: string; frame: string }; // terminalFor(), for a terminal
  siteUrl?: string; // the wolt's site at the lodge's own https address, for a site opened in a tab of its own
};

export function place(s: Surface, f: Facts): Place {
  const { layout, from } = f;
  if (layout === "alone") return { at: "none", why: "a page alone shows only itself" };
  const dock = layout === "dock";
  switch (s.kind) {
    case "chat":
      if (from === "map")
        return dock || layout === "phone" ? { at: "popup", thread: s.thread } : { at: "pane", thread: s.thread };
      return dock ? { at: "tab", id: "chat:" + s.thread, beside: false } : { at: "pane", thread: s.thread };
    case "page":
      if (dock)
        return from === "chat" && f.oneWolt && s.thread
          ? { at: "side", thread: s.thread, key: "p:" + s.id }
          : { at: "tab", id: "page:" + s.id, beside: true };
      return from === "tray" || f.trayOpen ? { at: "sheet", key: "p:" + s.id } : { at: "overlay" };
    case "site":
      // kept as it was: /site opens the whole site in a tab of its own, on every layout
      if (from === "command")
        return f.siteUrl
          ? { at: "window", url: f.siteUrl }
          : { at: "none", why: "no secure lodge address for the site" };
      if (dock)
        return (from === "chat" || from === "tray") && s.thread
          ? { at: "side", thread: s.thread, key: "site" }
          : { at: "tab", id: "site:" + s.wolt, beside: true };
      return { at: "sheet", key: "site" };
    case "terminal": {
      const t = f.terminal;
      if (!t?.link) return { at: "none", why: "no terminal for this chat's session" };
      if (dock && t.frame) return { at: "face", thread: s.thread, url: t.frame, in: from === "map" ? "popup" : "tab" };
      if (t.frame) return { at: "overlay", url: t.frame }; // medium and phone: framed over the chat, one tap back
      return { at: "window", url: t.link };
    }
    case "map":
      return dock
        ? { at: "tab", id: "map", beside: false }
        : layout === "phone"
          ? { at: "overlay" }
          : { at: "none", why: "no map in the medium layout" };
  }
}

// One close rule per place: what its ×, Back or Escape does.
export type Close =
  "close-tab" | "side-default" | "back-to-chat" | "close-chat" | "close-popup" | "put-tray-away" | "clear" | "nothing";
export const closeOf = (p: Place): Close =>
  (
    ({
      tab: "close-tab", // the tab goes; the chat beside it stays
      side: "side-default", // the side goes back to the newest page, else the site
      face: "back-to-chat", // the terminal face turns back into the chat
      pane: "close-chat", // back to the chat list
      popup: "close-popup", // the map stays
      sheet: "put-tray-away", // the whole tray goes, whatever it was on
      overlay: "clear", // only that one thing goes
      window: "nothing",
      none: "nothing",
    }) as const
  )[p.at];

// The one terminal rule: the link for the session this one-wolt chat talks to now, at https (chatTerminal), and
// framed in the page only when it is at the lodge's own address, the one the room says this page may frame.
// `own` is this page's own address, given only when the room is the lodge itself and its terminal page is here
// (and the page's lock lets it frame its own address): then the terminal is framed from here, alone (view=terminal),
// whatever address the link was written with, and a lodge with no public address still gets its link.
export function terminalFor(
  said: Msg[],
  wolt: string,
  lodgeBase: string,
  own = "",
  now = "",
): { link: string; frame: string } {
  // the lodge's own word on the chat's session wins over what its messages last named
  const list: Msg[] = now.startsWith(`${wolt}-`)
    ? [...said, { id: "", n: 0, at: 0, kind: "wolt", meta: { session: now } }]
    : said;
  let link = chatTerminal(list, wolt) || "";
  let frame = "";
  if (own) {
    try {
      // the session a message last named; else the one the chat was opened on (a chat joined to a running session)
      const chosen = list.filter((m) => m.meta?.session).at(-1)?.meta?.session || list[0]?.session || "";
      const session =
        (link && new URL(link).searchParams.get("session")) || (chosen.startsWith(`${wolt}-`) ? chosen : "");
      if (session) {
        const url = new URL("/tui", own);
        url.searchParams.set("session", session);
        if (!link) link = url.href;
        url.searchParams.set("view", "terminal");
        frame = url.href;
      }
    } catch {
      /* not framed */
    }
    return { link, frame };
  }
  try {
    if (link && lodgeBase && new URL(link).origin === new URL(lodgeBase).origin) frame = link;
  } catch {
    /* not framed */
  }
  return { link, frame };
}

// What each chat's side (the dock) or tray (medium, phone) shows, and the pages you took off it, in one shape on this
// device: lodge-side = { [thread]: { at?: "site" | "p:ID", off?: [page ids] } }. Until it is first written, the keys
// it replaces are read and merged, so nobody loses what they saved; they are left in place. Once written it holds all
// of that and is the whole memory, so a page put back on a side stays back.
export type Side = { at?: string; off?: string[] };
export const SIDE_KEY = "lodge-side";
const OLD_AT = "lodge-dock-side-at",
  OLD_OFF = ["lodge-dock-side-off", "lodge-tray-off"];
const OFF_MAX = 200;
const obj = (s: string | null): Record<string, unknown> => {
  try {
    const v = JSON.parse(s || "{}");
    return v && typeof v === "object" && !Array.isArray(v) ? v : {};
  } catch {
    return {};
  }
};
const ids = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);

export function readSide(read: (k: string) => string | null): Record<string, Side> {
  const get = (k: string) => {
    try {
      return read(k);
    } catch {
      return null;
    }
  }; // no storage (private mode): nothing remembered
  const out: Record<string, Side> = {};
  const add = (t: string, at: unknown, off: string[]) => {
    const was = out[t] || {},
      now: Side = { ...was };
    if (typeof at === "string" && at) now.at = at;
    if (off.length) now.off = [...new Set([...(was.off || []), ...off])].slice(-OFF_MAX);
    out[t] = now;
  };
  const now = get(SIDE_KEY),
    written = (() => {
      try {
        const v = JSON.parse(now || "null");
        return !!v && typeof v === "object" && !Array.isArray(v);
      } catch {
        return false;
      }
    })();
  if (!written) {
    for (const [t, v] of Object.entries(obj(get(OLD_AT)))) add(t, v, []);
    for (const k of OLD_OFF) for (const [t, v] of Object.entries(obj(get(k)))) add(t, undefined, ids(v));
  }
  for (const [t, v] of Object.entries(obj(now))) {
    const s = v && typeof v === "object" ? (v as Record<string, unknown>) : {};
    add(t, s.at, ids(s.off));
  }
  return out;
}

// the whole memory with one chat's side changed; the caller stores JSON.stringify of it under SIDE_KEY
export function withSide(all: Record<string, Side>, thread: string, change: Side): Record<string, Side> {
  const was = all[thread] || {},
    now: Side = { ...was, ...change };
  if (change.off) now.off = [...new Set(change.off)].slice(-OFF_MAX);
  return { ...all, [thread]: now };
}
