// The line over an open thread in the embedded chat that says a reply came in somewhere else in its session.
import { useMemo } from "react";
import type { Msg, State } from "./room";
import { isRoutingNote, sessionStreamFor, shortSession } from "./SessionStream";
import { threadTitle } from "./Threads";

type Stream = ReturnType<typeof sessionStreamFor>;

export function useSiblingNotice(o: {
  thread: string; // the open thread, "" when no thread is open
  threadSes: string;
  streamSes: string;
  streamData: Stream;
  wName: string;
  roots: Msg[];
  replies: Map<string, Msg[]>;
  state: State;
  seen: Record<string, number>;
  floor: number; // the open thread's own first message: nothing before it is news
  openThread: (id: string) => void;
  openStream: () => void;
}) {
  const { thread, threadSes, streamSes, streamData, wName, roots, replies, state, seen, floor, openThread } = o;
  const openStream = o.openStream;
  // biome-ignore lint/correctness/useExhaustiveDependencies: openStream is made anew each render and only called on a tap
  return useMemo(() => {
    if (!thread || !threadSes || threadSes === "recent" || threadSes === "new") return null;
    const tStream =
      threadSes === streamSes ? streamData : sessionStreamFor(wName, threadSes, roots, replies, state, seen);
    const hasNew = (chatId: string, list: Msg[]) => {
      const from = seen[chatId] || floor;
      return list.some(
        (m) =>
          m.n > from &&
          !m.pending &&
          !m.failed &&
          (m.kind === "human" || m.kind === "wolt") &&
          !isRoutingNote(m) &&
          !(m.kind === "human" && m.email === state.me),
      );
    };
    const pId = tStream.primaryChatId;
    const pRoot = pId ? roots.find((r) => r.id === pId) : undefined;
    const pList = pId ? [...(pRoot ? [pRoot] : []), ...(replies.get(pId) || [])] : [];
    const primaryFresh = Boolean(pId && pId !== thread && hasNew(pId, pList));
    const freshSibs = tStream.threads.filter((t) => t.id !== thread && hasNew(t.id, [t.root, ...t.replies]));
    if (!primaryFresh && freshSibs.length === 0) return null;
    if (!primaryFresh && freshSibs.length === 1) {
      const sib = freshSibs[0];
      return { label: `New reply in “${threadTitle(sib.root)}”`, onOpen: () => openThread(sib.id) };
    }
    return { label: `New reply in ${shortSession(wName, threadSes) || wName || "session"}`, onOpen: openStream };
  }, [thread, threadSes, streamSes, streamData, wName, roots, replies, state, seen, floor, openThread]);
}
