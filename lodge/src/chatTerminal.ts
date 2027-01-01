import type { Msg } from "./room";
import type { LodgeSession } from "./sessionsApi";
import { LIVE_STATUSES } from "./sessionsListModel";

// A group has no one terminal: each wolt's is its own session's, the one running for this chat.
export const groupSeat = (rows: LodgeSession[], thread: string, wolt: string): LodgeSession | undefined =>
  rows.find(
    (x) =>
      x.wolt === wolt &&
      (x.group === thread || x.groups?.includes(thread)) &&
      LIVE_STATUSES.has((x.status || "").toLowerCase()),
  );

// That session's terminal: the address to link to, and the one to frame (`own`: the page's own, where it may).
export function seatTerminal(ses: LodgeSession, own: string): { link: string; frame: string } {
  const url = new URL("/tui", own);
  url.searchParams.set("session", ses.name);
  url.searchParams.set("view", "terminal");
  return { link: ses.terminal || url.href, frame: url.href };
}

// Only link to the terminal for the session currently bound to this one-wolt chat.
// `here` is the page's own address (the browser's, by default): see localTerminal.
export function chatTerminal(
  list: Msg[],
  wolt: string,
  here = typeof location === "undefined" ? "" : location.href,
): string | undefined {
  const selected = list.filter((m) => m.meta?.session).at(-1)?.meta?.session;
  const candidates = [...list].reverse().filter((m) => m.wolt === wolt && m.terminal);
  for (const m of candidates) {
    try {
      const url = new URL(m.terminal!);
      if (url.protocol !== "https:") continue;
      const session = url.searchParams.get("session");
      if (!session || (selected && session !== selected)) continue;
      return url.href;
    } catch {
      /* malformed terminal URLs are not links */
    }
  }
  return selected ? localTerminal(selected, wolt, here) : undefined;
}

// A lodge with no public address gives no terminal links: the lodge only sends https ones. Opened on this computer,
// at native-phone.localhost[:port], the lodge itself is localhost on that same port, so the page can make the link,
// to the session this chat talks to now and only if that session is this wolt's. Nowhere else: plain http to a
// terminal is only fine when it never leaves the computer.
function localTerminal(session: string, wolt: string, here: string): string | undefined {
  if (!session.startsWith(`${wolt}-`)) return undefined;
  try {
    const page = new URL(here);
    if (page.protocol !== "http:" || page.hostname !== "native-phone.localhost") return undefined;
    const url = new URL(`http://localhost${page.port ? `:${page.port}` : ""}/tui`);
    url.searchParams.set("session", session);
    return url.href;
  } catch {
    return undefined;
  }
}
