// Authoritative 1:1 chat session bar, two-way continuation banners, read-only/ended/frozen/unconfirmed footer,
// 409 conflict draft recovery, and stopped-session one-tap Resume bar.
import * as Popover from "@radix-ui/react-popover";
import {
  ArrowUpLeft,
  ChevronDown,
  CornerDownRight,
  Ellipsis,
  Pencil,
  Play,
  Plus,
  Square,
  SquareTerminal,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import type { State } from "./room";
import { resumeLodgeSession, stopLodgeSession } from "./sessionsApi";
import { LIVE_STATUSES, STOPPED_STATUSES, shortSessionTag } from "./sessionsListModel";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Dot, type DOT, MenuRow } from "./ui/parts";
import { Press } from "./ui/Press";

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
  right,
  link,
  extra,
  bare,
  name,
  onRename,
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
  right?: ReactNode; // the chat / terminal switch, where the pane has one: it takes the place of the terminal button
  link?: ReactNode; // shown only when the line to the lodge or the terminal is not up
  extra?: ReactNode; // one more button beside the menu: on a phone, the side pane's
  onRename?: () => void; // on a phone the chat's name is not a box to tap: renaming is in the menu
  name?: string; // with bare: the chat's name, drawn here so that the name and the session's line are one thing to tap
  bare?: boolean; // on a phone the chat's own head holds this: no band of its own, and its two halves are cells of that head's grid
}) {
  const [menu, setMenu] = useState(false);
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
    setMenu(false);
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

  const dot: keyof typeof DOT = isWorking ? "working" : isLive ? "awake" : "off";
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

  // the dot already says working and live; a word is kept only for what the dot's grey cannot tell apart
  const dotSays = isWorking || isLive;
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
    <div className={bare ? "contents" : "flex-none border-b border-line bg-pane-head"}>
      <div
        data-chat-session-bar
        className={bare ? "contents" : "flex items-center gap-1.5 px-3 py-1.5 min-w-0 overflow-hidden"}
      >
        <Popover.Root
          open={menu}
          onOpenChange={(on) => {
            setMenu(on);
            if (!on) setConfirmStop(false);
          }}
        >
          {bare ? (
            <div
              className={`col-start-2 ${name === undefined ? "row-start-2" : "row-start-1 row-span-2"} flex items-center gap-1.5 min-w-0`}
            >
              {/* the chat's name and its session's line are one way in: a tap anywhere on them opens what there is to know and do */}
              <Popover.Trigger asChild>
                <Press
                  press="none"
                  aria-label={`Session ${tag}, ${statusWord}: details`}
                  className="flex-1 min-w-0 flex flex-col items-stretch border-0 bg-transparent p-0 py-1 text-left cursor-pointer overflow-hidden rounded-field active:bg-wash"
                >
                  {name !== undefined && (
                    <span className="flex items-center gap-1 min-w-0">
                      <span className="min-w-0 truncate font-semibold text-reading text-ink">{name}</span>
                      <ChevronDown size={14} className="flex-none text-dim" aria-hidden />
                    </span>
                  )}
                  <span className="flex items-center gap-1.5 min-w-0">
                    <Dot state={dot} className="flex-none" />
                    <span className="flex-none text-caption font-semibold text-ink">{wolt}</span>
                    <span className="min-w-0 truncate font-mono text-label text-dim" title={session || tag}>
                      {[tag, dotSays ? "" : statusWord, engineLabel].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                </Press>
              </Popover.Trigger>
              {link}
            </div>
          ) : (
            <div className="contents">
              <Dot state={dot} className="flex-none" />
              <span className="flex-none text-caption font-semibold text-ink">{wolt}</span>
              <span className="min-w-0 truncate font-mono text-caption text-ink" title={session || tag}>
                {tag}
              </span>
              <span
                className={dotSays ? "sr-only" : "flex-none font-mono text-label text-dim"}
              >{`· ${statusWord}`}</span>

              {engineLabel && (
                <span
                  className="min-w-0 max-w-36 truncate font-mono text-label text-dim"
                  title="The model this session runs on"
                >
                  {`· ${engineLabel}`}
                </span>
              )}
              {link}
            </div>
          )}
          {!bare && <span className="flex-1" />}
          <div className={bare ? "col-start-3 row-start-1 row-span-2 flex items-center" : "contents"}>
            {right}
            {!right &&
              isLive &&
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

            {extra}
            {/* what is rarer than reading and switching face: a new chat, another model, stopping */}
            {!bare && (
              <Popover.Trigger asChild>
                <IconButton
                  press="none"
                  label="More for this chat"
                  size="sm"
                  tone="plain"
                  icon={<Ellipsis size={16} aria-hidden />}
                />
              </Popover.Trigger>
            )}
            <Popover.Portal>
              <Popover.Content
                align={bare ? "start" : "end"}
                sideOffset={4}
                data-chat-session-menu
                className="z-popover w-72 py-1.5 rounded-field border border-line bg-panel shadow-raise"
              >
                {bare && (
                  <div data-session-card className="px-3 pt-1 pb-2 mb-1.5 border-b border-line min-w-0">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <Dot state={dot} className="flex-none" />
                      <span className="font-mono text-caption font-semibold text-ink break-all">{session || tag}</span>
                    </div>
                    <div className="font-mono text-label text-dim break-words">
                      {statusWord}
                      {engineLabel ? ` · ${engineLabel}` : ""}
                    </div>
                  </div>
                )}
                {onRename && (
                  <MenuRow
                    lead={<Pencil size={15} className="flex-none text-dim" aria-hidden />}
                    onClick={() => {
                      setMenu(false);
                      onRename();
                    }}
                  >
                    Rename this chat
                  </MenuRow>
                )}
                <MenuRow
                  lead={<Plus size={16} className="flex-none text-dim" aria-hidden />}
                  onClick={() => {
                    setMenu(false);
                    onNewSession();
                  }}
                >
                  {`New chat with ${wolt}`}
                  <span className="block text-small text-dim">A new session; pick its model there</span>
                </MenuRow>
                {isLive &&
                  session &&
                  (confirmStop ? (
                    <MenuRow
                      lead={<Square size={14} className="flex-none text-acc" aria-hidden />}
                      disabled={stopping}
                      onClick={() => void handleStop().then(() => setMenu(false))}
                    >
                      <span className="text-acc font-semibold">{stopping ? "Stopping…" : `Yes, stop ${tag}`}</span>
                      <span className="block text-small text-dim">This chat becomes read-only</span>
                    </MenuRow>
                  ) : (
                    <MenuRow
                      lead={<Square size={14} className="flex-none text-dim" aria-hidden />}
                      onClick={() => setConfirmStop(true)}
                    >
                      Stop this session
                    </MenuRow>
                  ))}
              </Popover.Content>
            </Popover.Portal>
          </div>
        </Popover.Root>
      </div>

      {stopErr && (
        <div className={`${bare ? "col-span-full" : "px-3"} pb-1.5 font-mono text-label text-acc`}>{stopErr}</div>
      )}

      {fromRef && (
        // the whole strip is the way back, not only the name in it. In the chat's own head it runs edge to edge.
        <Press
          press="none"
          data-continued-from
          onClick={() => onOpenThread(fromRef.thread)}
          className={`${bare ? "col-span-full -ml-1 -mr-2 -mb-1 mt-1 " : "w-full "}flex items-center gap-1.5 px-3 py-1.5 border-0 border-t border-solid border-line bg-wash font-mono text-label text-dim text-left min-w-0 cursor-pointer hover:text-ink active:bg-wash-faint`}
        >
          <ArrowUpLeft size={13} className="flex-none text-acc" aria-hidden />
          <span className="flex-none">Continued from</span>
          <span className="min-w-0 truncate text-acc underline underline-offset-2">
            {continuationLabel(fromRef, wolt, state)}
          </span>
        </Press>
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

  const info = state.session_info?.[thread];
  const infoStatus = (info?.status || "").toLowerCase();
  const canResume = Boolean(session) && STOPPED_STATUSES.has(infoStatus) && info?.openable !== false;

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

  const frozen = state.frozen?.[thread];
  const ended = state.ended?.[thread];
  const unconfirmed = state.unconfirmed?.[thread];

  // stopped, and the lodge could not wake it by itself: a message will not get there, but you can still try it by hand
  const byHand = Boolean(ended && !frozen && canResume && info?.auto_resumable === false);
  if (frozen || ended || unconfirmed) {
    const headline = frozen
      ? "History only. This chat is no longer bound to a live session."
      : byHand
        ? "This session stopped and did not wake by itself. Resume it, or start a new chat."
        : ended
          ? "This session has ended. Start a new chat to keep going."
          : "Could not confirm this session started. Start a new chat to continue.";
    return (
      <div
        role="status"
        data-readonly-footer
        className="flex-none px-4 py-3 border-t border-line bg-wash flex flex-wrap items-center gap-3"
      >
        <div className="flex-1 min-w-0 font-mono text-caption text-dim">{headline}</div>
        {byHand && (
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
        )}
        <Button
          size="sm"
          tone="main"
          press="none"
          icon={<Plus size={14} aria-hidden />}
          onClick={() => onNewChat({ wolt, continuedFrom: thread })}
        >
          New chat
        </Button>
        {byHand && resumeErr && <span className="w-full font-mono text-label text-acc">{resumeErr}</span>}
      </div>
    );
  }

  if (!canResume) return null;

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
