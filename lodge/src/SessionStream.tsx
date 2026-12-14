// Shared UI bar and threads sheet for session-bound Lodge streams and page-linked Slack threads.
import { useEffect, useState } from "react";
import { ArrowLeft, FileText, Lock, MessagesSquare, X, Zap } from "lucide-react";
import { fetchWoltSessions, type SessionItem } from "./room";
import {
  type SessionStreamModel,
  type ThreadSummary,
  chatSessionOf,
  chatWoltOf,
  replyCount,
  shortSession,
} from "./sessionModel";

export function useWoltRecentSession(wolt: string) {
  const [live, setLive] = useState<SessionItem[]>([]);
  const [old, setOld] = useState<SessionItem[]>([]);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    if (!wolt) return;
    let on = true;
    setReady(false);
    Promise.all([fetchWoltSessions(wolt, false), fetchWoltSessions(wolt, true)]).then(([a, b]) => {
      if (on) {
        setLive(a || []);
        setOld(b || []);
        setReady(true);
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
  return { recent, ready };
}
import { ago, threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { Chip, Dot, Row } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { shortPagePath } from "./ui/QuoteCard";
import { Sheet } from "./ui/Sheet";

export * from "./sessionModel";

export function latestKnownSession(
  recentName: string | undefined,
  wolt: string,
  roots: import("./room").Msg[],
  replies: Map<string, import("./room").Msg[]>,
  state: import("./room").State,
): string {
  if (recentName) return recentName;
  for (let i = roots.length - 1; i >= 0; i--) {
    const r = roots[i];
    const list = replies.get(r.id) || [];
    if (chatWoltOf(r, [r, ...list], state) !== wolt) continue;
    const s = chatSessionOf(r.id, r, list, state);
    if (s && s !== "recent" && s !== "new") return s;
  }
  return "";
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
