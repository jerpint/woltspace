// A lodge phone remembers its last screen locally so it shows immediately while polling.
import { relayRoom } from "./relay";
import type { Msg, State } from "./room";

const SNAP = "lodge-snapshot",
  SNAP_MSGS = 150;

export function snapshot(): { state: State; msgs: Msg[] } | null {
  if (relayRoom) return null;
  try {
    const d = JSON.parse(localStorage.getItem(SNAP) || "null");
    return d?.state?.lodge ? d : null;
  } catch {
    return null;
  }
}

export function remember(state: State, msgs: Msg[]) {
  // the last messages, and of every chat its first message and its latest: a chat is listed from its first message,
  // so with only the last ones remembered, a busy chat pushed every other chat off the list until the room answered
  const real = msgs.filter((m) => !m.pending && !m.failed && m.kind !== "activity"),
    latest = new Map<string, Msg>();
  for (const m of real) if (m.thread) latest.set(m.thread, m);
  const ends = new Set<Msg>([...real.filter((m) => !m.thread), ...latest.values(), ...real.slice(-SNAP_MSGS)]);
  const keep = real.filter((m) => ends.has(m)).map(({ localUrl: _, to: _t, ...m }) => m);
  const { reactions: _r, cached: _c, more: _m, ...rest } = state;
  try {
    localStorage.setItem(SNAP, JSON.stringify({ state: rest, msgs: keep }));
  } catch {
    /* full or private: just slower next time */
  }
}
