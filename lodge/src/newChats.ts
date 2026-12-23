import type { Msg, State } from "./room";

// A chat you just started, or one whose first message has not gone through: the room does not list who is in it yet,
// so what you picked (Msg.to) stands in until it does.
export function withNewChats(state: State, msgs: Msg[]): State {
  const mine = msgs.filter((m) => m.to && !m.thread && !state.groups?.[m.id] && !state.who?.[m.id]);
  if (!mine.length) return state;
  const groups = { ...state.groups },
    who = { ...state.who };
  for (const { id, to = [] } of mine) {
    who[id] = Object.fromEntries(to.map((w) => [w, "in" as const]));
    if (to.length > 1) groups[id] = { gid: id, lead: to[0], members: to, closed: false };
  }
  return { ...state, groups, who };
}
