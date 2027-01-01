// Shared UI bar and threads sheet for session-bound Lodge streams and page-linked Slack threads.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, FileText, Lock, MessagesSquare, X, Zap } from "lucide-react";
import { fetchWoltSessions, type Msg, type SessionItem, type State } from "./room";
import {
  type SessionStreamModel,
  type ThreadSummary,
  chatOriginOf,
  chatSessionOf,
  newestWoltChat,
  replyCount,
  shortSession,
  woltChats,
} from "./sessionModel";

export function useWoltRecentSession(wolt: string) {
  const [live, setLive] = useState<SessionItem[]>([]);
  const [old, setOld] = useState<SessionItem[]>([]);
  useEffect(() => {
    if (!wolt) return;
    let on = true;
    Promise.all([fetchWoltSessions(wolt, false), fetchWoltSessions(wolt, true)]).then(([a, b]) => {
      if (on) {
        setLive(a || []);
        setOld(b || []);
      }
    });
    return () => {
      on = false;
    };
  }, [wolt]);
  const recent = live[0]
    ? { name: live[0].name, resting: false }
    : old[0]
      ? { name: old[0].name, resting: true }
      : null;
  return { recent };
}
import { ago, threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { Chip, Dot, Row } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { shortPagePath } from "./ui/QuoteCard";
import { Sheet } from "./ui/Sheet";

export * from "./sessionModel";

export function useEmbedSeed({
  wName,
  inApp,
  appRefused,
  hasError,
  view,
  roots,
  replies,
  state,
  navd,
  threadId,
  restoring,
  setView,
  setThreadId,
  setComposerSlot,
  setSessionTarget,
}: {
  wName: string;
  inApp: boolean;
  appRefused: boolean;
  hasError: boolean;
  view: "draft" | "thread" | "stream";
  roots: Msg[];
  replies: Map<string, Msg[]>;
  state: State;
  navd: boolean;
  threadId: string;
  restoring: { current: boolean };
  setView: (v: "draft" | "thread" | "stream") => void;
  setThreadId: (id: string) => void;
  setComposerSlot: (id: string) => void;
  setSessionTarget: (s: string) => void;
}) {
  const [activeSession, setActiveSession] = useState("");
  const [preferredChatId, setPreferredChatId] = useState("");
  const seeded = useRef("");
  const remembered = useRef("");
  const ownRoots = useMemo(() => woltChats(wName, roots, replies, state), [wName, roots, replies, state]);
  const plainRoots = useMemo(() => roots.filter((r) => !chatOriginOf(r.id, r, state)), [roots, state]);
  const newestChat = useMemo(() => newestWoltChat(wName, roots, replies, state), [wName, roots, replies, state]);
  const latestSes = newestChat?.session || "";
  if (state.cached && wName && ownRoots.length > 0) remembered.current = wName;

  const loading =
    view === "stream" &&
    !navd &&
    !activeSession &&
    remembered.current !== wName &&
    (!state.me || Boolean(state.more) || (inApp && !wName && !appRefused && !hasError));

  const selectSession = useCallback(
    (ses: string) => {
      seeded.current = wName;
      restoring.current = false;
      setActiveSession((prev) => {
        setPreferredChatId((cur) =>
          prev === ses && cur && plainRoots.some((r) => r.id === cur)
            ? cur
            : ses
              ? newestWoltChat(wName, plainRoots, replies, state, ses)?.id || ""
              : "",
        );
        return ses;
      });
    },
    [wName, plainRoots, replies, state, restoring],
  );

  const lockChat = useCallback(() => {
    if (!wName || seeded.current === wName) return;
    seeded.current = wName;
    restoring.current = false;
    const curSes = activeSession || latestSes;
    if (curSes) setActiveSession(curSes);
    if (!preferredChatId && curSes) {
      const pid = newestWoltChat(wName, plainRoots, replies, state, curSes)?.id || "";
      if (pid) setPreferredChatId(pid);
    }
  }, [wName, activeSession, latestSes, preferredChatId, plainRoots, replies, state, restoring]);

  useEffect(() => {
    if (!state.me || state.cached || state.more || !wName) return;
    const plainFor = (ses: string) => (ses ? newestWoltChat(wName, plainRoots, replies, state, ses)?.id || "" : "");
    if (restoring.current) {
      restoring.current = false;
      seeded.current = wName;
      const found = threadId ? roots.find((r) => r.id === threadId) : undefined;
      if (found) {
        const ses = chatSessionOf(found.id, found, replies.get(found.id) || [], state);
        if (ses) setActiveSession(ses);
        setPreferredChatId(chatOriginOf(found.id, found, state) ? plainFor(ses) : found.id);
        return;
      }
      setThreadId("");
      setComposerSlot("");
      if (newestChat) {
        if (newestChat.session) setActiveSession(newestChat.session);
        setPreferredChatId(newestChat.origin ? plainFor(newestChat.session) : newestChat.id);
        setView("stream");
      } else {
        setSessionTarget("new");
        setView("draft");
      }
      return;
    }
    if (seeded.current === wName) {
      if (activeSession && !preferredChatId) {
        const pid = plainFor(activeSession);
        if (pid) setPreferredChatId(pid);
      }
      return;
    }
    seeded.current = wName;
    if (!newestChat) {
      if (!navd) {
        setSessionTarget("new");
        setView("draft");
      }
      return;
    }
    if (newestChat.session) setActiveSession(newestChat.session);
    setPreferredChatId(newestChat.origin ? plainFor(newestChat.session) : newestChat.id);
    if (navd) return;
    if (newestChat.origin || !newestChat.session) {
      setThreadId(newestChat.id);
      setComposerSlot(newestChat.id);
      setView("thread");
    } else {
      setView("stream");
    }
  }, [
    state.me,
    state.cached,
    state.more,
    wName,
    navd,
    roots,
    plainRoots,
    replies,
    state,
    threadId,
    newestChat,
    activeSession,
    preferredChatId,
    restoring,
    setView,
    setThreadId,
    setComposerSlot,
    setSessionTarget,
  ]);

  return {
    ownRoots,
    newestChat,
    latestSes,
    loading,
    lockChat,
    activeSession,
    setActiveSession,
    selectSession,
    preferredChatId,
    setPreferredChatId,
  };
}

export function formatDraftSessionLabel(
  wolt: string,
  target: string,
  recent: { name: string; resting: boolean } | null,
): string {
  if (target === "new") return "+ new session";
  if (target === "recent") {
    if (!recent) return "+ new session";
    const s = shortSession(wolt, recent.name);
    return recent.resting ? `${s} · wake` : s;
  }
  return shortSession(wolt, target);
}

export function SessionThreadsSheet({
  label,
  threads,
  onSelect,
  onClose,
}: {
  label: string;
  threads: ThreadSummary[];
  onSelect: (threadId: string) => void;
  onClose: () => void;
}) {
  return (
    <Sheet label="Session threads" onClose={onClose} z="var(--z-index-sheet)" size="fit" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2 flex items-center">
            <b className="flex-1 font-mono text-ui text-dim tracking-wide">{`${label.toUpperCase()} · THREADS`}</b>
            <IconButton press="none" label="Close" size="md" icon={<X size={18} aria-hidden />} onClick={onClose} />
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-4">
            {threads.map((t) => {
              const n = replyCount(t.replies);
              const count = `${n} ${n === 1 ? "reply" : "replies"}`;
              return (
                <Row
                  key={t.id}
                  lead={<Dot state={t.fresh ? "working" : "resting"} />}
                  title={threadTitle(t.root)}
                  line={t.origin?.page ? `${shortPagePath(t.origin.page)} · ${count}` : count}
                  aside={ago(t.lastAt)}
                  onClick={() => {
                    onClose();
                    onSelect(t.id);
                  }}
                />
              );
            })}
          </div>
        </>
      )}
    </Sheet>
  );
}

export function SessionContextBar({
  stream,
  onOpenThread,
  onBackToSession,
  onPickDraftSession,
  draftSessionLabel,
}: {
  stream: SessionStreamModel;
  onOpenThread: (threadId: string) => void;
  onBackToSession?: () => void;
  onPickDraftSession?: () => void;
  draftSessionLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  if (stream.mode === "plain") return null;
  if (stream.mode === "stream" && stream.threads.length === 0) return null;
  const short = shortSession(stream.wolt, stream.session);
  const freshCount = stream.threads.filter((t) => t.fresh).length;

  return (
    <>
      <div
        data-session-bar={stream.mode}
        className="flex-none flex items-center gap-1.5 px-3 py-1.5 border-b border-line bg-pane-head min-w-0 overflow-hidden"
      >
        {stream.mode === "thread" ? (
          <>
            {onBackToSession && short && !stream.isDraft && (
              <span className="min-w-12 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden">
                <Pill
                  onClick={onBackToSession}
                  title={`Back to ${stream.session}`}
                  icon={<ArrowLeft size={12} className="flex-none" aria-hidden />}
                >
                  <span className="min-w-0 truncate">{short}</span>
                </Pill>
              </span>
            )}
            {stream.origin?.page && (
              <span className="min-w-12 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden">
                <Chip
                  title={stream.origin.page}
                  icon={<FileText size={12} className="flex-none text-acc" aria-hidden />}
                >
                  <span className="min-w-0 truncate">{shortPagePath(stream.origin.page)}</span>
                </Chip>
              </span>
            )}
            <span className="flex-1" />
            {stream.isDraft && onPickDraftSession ? (
              <span className="min-w-12 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden">
                <Pill
                  onClick={onPickDraftSession}
                  title="Choose target session before sending"
                  icon={<Zap size={12} className="flex-none text-acc" aria-hidden />}
                >
                  <span className="min-w-0 truncate">{draftSessionLabel || short || "most recent"}</span>
                </Pill>
              </span>
            ) : short ? (
              <span
                title={`Locked to session ${stream.session}`}
                className="flex-none inline-flex items-center gap-1 px-1.5 h-6 rounded-full font-mono text-caption text-dim"
              >
                <Lock size={11} aria-hidden />
                <span className={onBackToSession ? "hidden sm:inline" : ""}>{onBackToSession ? "locked" : short}</span>
              </span>
            ) : null}
          </>
        ) : (
          <>
            {short && (
              <span className="min-w-12 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden">
                <Chip
                  title={`Session ${stream.session}`}
                  icon={<Zap size={12} className="flex-none text-acc" aria-hidden />}
                >
                  <span className="min-w-0 truncate">{short}</span>
                </Chip>
              </span>
            )}
            <span className="flex-1" />
            <Pill
              on={open || freshCount > 0}
              onClick={() => setOpen(true)}
              title="Threads bound to this session"
              icon={<MessagesSquare size={12} className="flex-none" aria-hidden />}
            >
              {`Threads · ${stream.threads.length}${freshCount ? ` (${freshCount} new)` : ""}`}
            </Pill>
          </>
        )}
      </div>
      {open && (
        <SessionThreadsSheet
          label={short || stream.wolt}
          threads={stream.threads}
          onSelect={onOpenThread}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
