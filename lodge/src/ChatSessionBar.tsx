// Authoritative 1:1 chat session bar, two-way continuation banners, read-only/ended/frozen/unconfirmed footer,
// 409 conflict draft recovery, and stopped-session one-tap Resume bar.
import { ArrowUpLeft, CornerDownRight, Play, Plus, Square, SquareTerminal } from "lucide-react";
import { useState } from "react";
import type { State } from "./room";
import { resumeLodgeSession, stopLodgeSession } from "./sessionsApi";
import { LIVE_STATUSES, STOPPED_STATUSES, shortSessionTag } from "./sessionsListModel";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Dot, type DOT } from "./ui/parts";
import { Pill } from "./ui/Pill";

export type ConflictDraft = {
  thread: string;
  wolt: string;
  text: string;
  reason: string;
};

export function isReadOnlyChat(thread: string, state: Pick<State, "frozen" | "ended" | "unconfirmed">): boolean {
  if (!thread) return false;
  return Boolean(state.frozen?.[thread] || state.ended?.[thread] || state.unconfirmed?.[thread]);
}

function continuationLabel(ref: { thread: string; session?: string }, wolt: string, state: State): string {
  const renamed = state.names?.[ref.thread];
  if (renamed) return renamed;
  if (ref.session) return shortSessionTag(ref.session, wolt);
  return "previous chat";
}

export function ChatSessionBar({
  thread,
  wolt,
  session,
  state,
  terminal,
  onTerminal,
  onNewSession,
  onOpenThread,
  onStopped,
}: {
  thread: string;
  wolt: string;
  session: string;
  state: State;
  terminal?: string;
  onTerminal?: () => void;
  onNewSession: () => void;
  onOpenThread: (threadId: string) => void;
  onStopped?: () => void;
}) {
  const [confirmStop, setConfirmStop] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [stopErr, setStopErr] = useState("");
  const barKey = `${thread}:${session}`;
  const [prevBarKey, setPrevBarKey] = useState(barKey);
  if (prevBarKey !== barKey) {
    setPrevBarKey(barKey);
    setConfirmStop(false);
    setStopping(false);
    setStopErr("");
  }

  if (!wolt || state.groups?.[thread]) return null;

  const isFrozen = Boolean(state.frozen?.[thread]);
  const isEnded = Boolean(state.ended?.[thread]);
  const isUnconfirmed = Boolean(state.unconfirmed?.[thread]);
  const info = state.session_info?.[thread];
  const infoStatus = (info?.status || "").toLowerCase();
  const isLive = !isFrozen && !isEnded && !isUnconfirmed && LIVE_STATUSES.has(infoStatus);
  const isWorking = isLive && (state.working_in?.[wolt] || []).includes(thread);
  const isStopping = !isFrozen && !isEnded && !isUnconfirmed && infoStatus === "stopping";
  const isStopped = !isFrozen && !isEnded && !isUnconfirmed && STOPPED_STATUSES.has(infoStatus);

  const dot: keyof typeof DOT = isWorking ? "working" : isLive ? "resting" : "off";
  const statusWord = isFrozen
    ? "history"
    : isEnded
      ? "ended"
      : isUnconfirmed
        ? "unconfirmed"
        : isWorking
          ? "working"
          : isLive
            ? "live"
            : isStopping
              ? "stopping"
              : isStopped
                ? "stopped"
                : session
                  ? "bound"
                  : "new";

  const tag = session ? shortSessionTag(session, wolt) : "new chat";
  const woltObj = state.members.wolts.find((w) => w.wolt === wolt);
  const engineLabel = info?.model || info?.harness || woltObj?.model || woltObj?.harness || "";
  const fromRef = state.continued_from?.[thread];

  const handleStop = async () => {
    if (!session) return;
    setStopping(true);
    setStopErr("");
    const fail = await stopLodgeSession(wolt, session);
    setStopping(false);
    setConfirmStop(false);
    if (fail) {
      setStopErr(fail);
      return;
    }
    window.dispatchEvent(new Event("room:refresh"));
    onStopped?.();
  };

  return (
    <div className="flex-none border-b border-line bg-pane-head">
      <div data-chat-session-bar className="flex items-center gap-1.5 px-3 py-1.5 min-w-0 overflow-hidden">
        <Dot state={dot} className="flex-none" />
        <span className="min-w-0 truncate font-mono text-caption font-semibold text-ink" title={session || tag}>
          {tag}
        </span>
        <span className="flex-none font-mono text-label text-dim">{`· ${statusWord}`}</span>
        <span className="flex-1" />

        {engineLabel && (
          <span className="min-w-0 max-w-36 shrink flex [&>*]:min-w-0 [&>*]:max-w-full [&>*]:overflow-hidden">
            <Pill onClick={onNewSession} title="Start a new session with another engine or model">
              <span className="min-w-0 truncate">{engineLabel}</span>
            </Pill>
          </span>
        )}

        {isLive &&
          (onTerminal || terminal) &&
          (onTerminal ? (
            <IconButton
              press="none"
              label="Open terminal"
              size="sm"
              tone="plain"
              icon={<SquareTerminal size={15} aria-hidden />}
              onClick={onTerminal}
            />
          ) : (
            <a
              href={terminal}
              target="_blank"
              rel="noopener noreferrer"
              aria-label="Open terminal"
              title="Open terminal"
              className="flex-none w-8 h-8 grid place-items-center rounded-field text-dim hover:bg-wash hover:text-ink no-underline"
            >
              <SquareTerminal size={15} aria-hidden />
            </a>
          ))}

        {isLive &&
          session &&
          (confirmStop ? (
            <Button size="sm" tone="main" press="none" disabled={stopping} onClick={() => void handleStop()}>
              {stopping ? "Stopping…" : "Stop?"}
            </Button>
          ) : (
            <IconButton
              press="none"
              label="Stop session"
              size="sm"
              tone="plain"
              disabled={stopping}
              icon={<Square size={13} aria-hidden />}
              onClick={() => setConfirmStop(true)}
            />
          ))}

        <Button
          size="sm"
          tone="plain"
          press="none"
          icon={<Plus size={13} aria-hidden />}
          onClick={onNewSession}
          title="Start a new session in a fresh chat"
        >
          New
        </Button>
      </div>

      {stopErr && <div className="px-3 pb-1.5 font-mono text-label text-acc">{stopErr}</div>}

      {fromRef && (
        <div
          data-continued-from
          className="flex items-center gap-1.5 px-3 py-1 border-t border-line bg-wash font-mono text-label text-dim min-w-0"
        >
          <ArrowUpLeft size={13} className="flex-none text-acc" aria-hidden />
          <span className="flex-none">Continued from</span>
          <LinkButton
            tone="warm"
            underline
            onClick={() => onOpenThread(fromRef.thread)}
            className="min-w-0 truncate font-mono text-label"
          >
            {continuationLabel(fromRef, wolt, state)}
          </LinkButton>
        </div>
      )}
    </div>
  );
}

export function ChatContinuationFooter({
  thread,
  wolt,
  state,
  onOpenThread,
}: {
  thread: string;
  wolt: string;
  state: State;
  onOpenThread: (threadId: string) => void;
}) {
  const nextList = state.continued_in?.[thread];
  if (!nextList?.length) return null;
  const items = [...nextList].reverse();
  return (
    <div
      data-continued-in
      className="flex-none flex flex-wrap items-center gap-1.5 px-3 py-1.5 border-t border-line bg-wash font-mono text-label text-dim"
    >
      <CornerDownRight size={13} className="flex-none text-acc" aria-hidden />
      <span className="flex-none">Continued in</span>
      {items.map((ref, idx) => (
        <span key={ref.thread} className="inline-flex items-center gap-1 min-w-0">
          {idx > 0 && <span aria-hidden>·</span>}
          <LinkButton
            tone="warm"
            underline
            onClick={() => onOpenThread(ref.thread)}
            className="min-w-0 truncate font-mono text-label"
          >
            {continuationLabel(ref, wolt, state)}
          </LinkButton>
        </span>
      ))}
    </div>
  );
}

export function ChatStatusFooter({
  thread,
  wolt,
  session,
  state,
  conflict,
  onNewChat,
  onDismissConflict,
}: {
  thread: string;
  wolt: string;
  session: string;
  state: State;
  conflict?: ConflictDraft | null;
  onNewChat: (opts: { wolt: string; continuedFrom: string; text?: string }) => void;
  onDismissConflict?: () => void;
}) {
  const [resuming, setResuming] = useState(false);
  const [resumeErr, setResumeErr] = useState("");
  const footerKey = `${thread}:${session}`;
  const [prevFooterKey, setPrevFooterKey] = useState(footerKey);
  if (prevFooterKey !== footerKey) {
    setPrevFooterKey(footerKey);
    setResuming(false);
    setResumeErr("");
  }

  if (!thread || !wolt || state.groups?.[thread]) return null;

  if (conflict) {
    return (
      <div
        role="alert"
        data-conflict-footer
        className="flex-none px-4 py-3 border-t border-acc bg-acc-soft flex flex-col gap-2"
      >
        <div className="font-mono text-caption font-semibold text-acc">{conflict.reason}</div>
        {conflict.text && (
          <div className="px-2.5 py-1.5 rounded-field border border-line bg-panel text-ui text-ink line-clamp-2">
            {conflict.text}
          </div>
        )}
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            tone="main"
            press="none"
            icon={<Plus size={14} aria-hidden />}
            onClick={() => onNewChat({ wolt, continuedFrom: thread, text: conflict.text })}
          >
            Send in new chat
          </Button>
          {onDismissConflict && (
            <Button size="sm" tone="plain" press="none" onClick={onDismissConflict}>
              Dismiss
            </Button>
          )}
        </div>
      </div>
    );
  }

  const frozen = state.frozen?.[thread];
  const ended = state.ended?.[thread];
  const unconfirmed = state.unconfirmed?.[thread];

  if (frozen || ended || unconfirmed) {
    const headline = frozen
      ? "History only. This chat is no longer bound to a live session."
      : ended
        ? "This session has ended. Start a new chat to keep going."
        : "Could not confirm this session started. Start a new chat to continue.";
    return (
      <div
        role="status"
        data-readonly-footer
        className="flex-none px-4 py-3 border-t border-line bg-wash flex items-center gap-3"
      >
        <div className="flex-1 min-w-0 font-mono text-caption text-dim">{headline}</div>
        <Button
          size="sm"
          tone="main"
          press="none"
          icon={<Plus size={14} aria-hidden />}
          onClick={() => onNewChat({ wolt, continuedFrom: thread })}
        >
          New chat
        </Button>
      </div>
    );
  }

  const info = state.session_info?.[thread];
  const infoStatus = (info?.status || "").toLowerCase();
  const canResume = Boolean(session) && STOPPED_STATUSES.has(infoStatus) && info?.openable !== false;

  if (!canResume) return null;

  const handleResume = async () => {
    setResuming(true);
    setResumeErr("");
    const fail = await resumeLodgeSession(wolt, session);
    setResuming(false);
    if (fail) {
      setResumeErr(fail);
      return;
    }
    window.dispatchEvent(new Event("room:refresh"));
  };

  return (
    <div
      data-resume-footer
      className="flex-none px-4 py-2 border-t border-line bg-wash flex flex-wrap items-center gap-2"
    >
      <span className="flex-1 min-w-0 font-mono text-caption text-dim">
        Session stopped. Send a message to wake it, or resume now.
      </span>
      <Button
        size="sm"
        tone="plain"
        press="none"
        icon={<Play size={13} aria-hidden />}
        disabled={resuming}
        onClick={() => void handleResume()}
      >
        {resuming ? "Resuming…" : "Resume"}
      </Button>
      {resumeErr && <span className="w-full font-mono text-label text-acc">{resumeErr}</span>}
    </div>
  );
}
