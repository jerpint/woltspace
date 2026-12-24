// A group chat's seats, in the chat's own head on a phone: who is in it and which of them is running, on one small
// line. A tap opens a card with one row a wolt: its session, how it stands, its model, and its terminal.
// A group is one chat with several seats, and each seat is one wolt's session.

import * as Popover from "@radix-ui/react-popover";
import { Pause, Pencil, Play, Plus, SquareTerminal } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import type { State } from "./room";
import { addGroupWolt, fetchSessions, type LodgeSession, pauseGroupWolt } from "./sessionsApi";
import { LIVE_STATUSES, shortSessionTag } from "./sessionsListModel";
import { IconButton } from "./ui/Button";
import { Dot, MenuRow } from "./ui/parts";
import { Press } from "./ui/Press";

const SHOWN = 3; // names on the line; the rest are a number

export function GroupSeatsBar({
  thread,
  state,
  sessions: given,
  onTerminal,
  onRename,
  controls,
  extra,
  link,
}: {
  thread: string;
  state: State;
  sessions?: LodgeSession[]; // for tests and callers that already have them; otherwise asked for here
  onTerminal?: (wolt: string, session: LodgeSession) => void; // the seat's own session: a group's messages do not say whose terminal is whose
  onRename?: () => void;
  controls?: boolean; // the owner's: pause a wolt in this chat, bring it back, add another
  extra?: ReactNode;
  link?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState<LodgeSession[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  useEffect(() => {
    if (given) return;
    let gone = false;
    const ask = () =>
      void fetchSessions().then((rows) => {
        if (!gone && rows) setAsked(rows);
      });
    ask();
    const timer = window.setInterval(ask, 10_000);
    return () => {
      gone = true;
      window.clearInterval(timer);
    };
  }, [given]);

  const group = state.groups?.[thread];
  if (!group) return null;
  const rows = given || asked || [];
  const seats = group.members.map((wolt) => {
    const session = rows.find((s) => s.wolt === wolt && (s.group === thread || s.groups?.includes(thread)));
    const live = Boolean(session && LIVE_STATUSES.has((session.status || "").toLowerCase()));
    const paused = state.who?.[thread]?.[wolt] === "paused";
    const working = live && (state.working_in?.[wolt] || []).includes(thread);
    return {
      wolt,
      session,
      live,
      paused,
      dot: (working ? "working" : live ? "awake" : "off") as "working" | "awake" | "off",
      word: paused
        ? "paused here"
        : working
          ? "working"
          : live
            ? "live"
            : session
              ? (session.status || "stopped").toLowerCase()
              : "not running",
      model: session?.model || session?.harness || "",
    };
  });
  const liveCount = seats.filter((s) => s.live && !s.paused).length;
  const pausedCount = seats.filter((s) => s.paused).length;
  const outside = state.members.wolts.filter((w) => !w.paused && !group.members.includes(w.wolt));
  const act = async (wolt: string, call: () => Promise<string | undefined | null>) => {
    setBusy(wolt);
    setErr("");
    const fail = await call();
    setBusy("");
    if (fail) setErr(fail);
    else window.dispatchEvent(new Event("room:refresh"));
  };

  return (
    <div data-group-seats-bar className="contents">
      <Popover.Root open={open} onOpenChange={setOpen}>
        <div className="col-start-2 row-start-2 flex items-center gap-1.5 min-w-0">
          <Popover.Trigger asChild>
            <Press
              press="none"
              aria-label={`${seats.length} wolts in this chat, ${liveCount} live: details`}
              className="min-w-0 flex items-center gap-1.5 border-0 bg-transparent p-0 py-1 text-left cursor-pointer overflow-hidden"
            >
              {seats.slice(0, SHOWN).map((s) => (
                <span key={s.wolt} className="flex-none flex items-center gap-1">
                  <Dot state={s.dot} className="flex-none" />
                  <span
                    className={`font-mono text-caption font-semibold ${s.paused ? "text-dim line-through" : "text-ink"}`}
                  >
                    {s.wolt}
                  </span>
                </span>
              ))}
              <span className="min-w-0 truncate font-mono text-label text-dim">
                {seats.length > SHOWN ? `+${seats.length - SHOWN} ` : ""}
                {`· ${liveCount} live`}
                {pausedCount ? ` · ${pausedCount} paused` : ""}
              </span>
            </Press>
          </Popover.Trigger>
          {link}
        </div>
        <div className="col-start-3 row-start-1 row-span-2 flex items-center">{extra}</div>
        <Popover.Portal>
          <Popover.Content
            align="start"
            sideOffset={4}
            data-group-seats-card
            className="z-popover w-80 max-w-[calc(100vw-1rem)] py-1.5 rounded-field border border-line bg-panel shadow-raise"
          >
            {seats.map((s) => (
              <div key={s.wolt} data-seat={s.wolt} className="flex items-center gap-2 px-3 py-1.5 min-w-0">
                <Dot state={s.dot} className="flex-none" />
                <div className="flex-1 min-w-0">
                  <div className="flex items-baseline gap-1.5 min-w-0">
                    <span className="flex-none font-semibold text-body text-ink">{s.wolt}</span>
                    {s.session && (
                      <span className="min-w-0 truncate font-mono text-label text-dim" title={s.session.name}>
                        {shortSessionTag(s.session.name, s.wolt)}
                      </span>
                    )}
                  </div>
                  <div className="font-mono text-label text-dim break-words">
                    {s.word}
                    {s.model ? ` · ${s.model}` : ""}
                  </div>
                </div>
                {controls && (
                  <IconButton
                    press="none"
                    label={s.paused ? `Bring ${s.wolt} back` : `Pause ${s.wolt} in this chat`}
                    size="sm"
                    tone="plain"
                    disabled={busy === s.wolt}
                    icon={s.paused ? <Play size={15} aria-hidden /> : <Pause size={15} aria-hidden />}
                    onClick={() => void act(s.wolt, () => pauseGroupWolt(thread, s.wolt, !s.paused))}
                  />
                )}
                {s.live && s.session && onTerminal && (
                  <IconButton
                    press="none"
                    label={`Open ${s.wolt}'s terminal`}
                    size="sm"
                    tone="plain"
                    icon={<SquareTerminal size={15} aria-hidden />}
                    onClick={() => {
                      setOpen(false);
                      if (s.session) onTerminal(s.wolt, s.session);
                    }}
                  />
                )}
              </div>
            ))}
            {err && <p className="px-3 py-1 m-0 font-mono text-label text-acc">{err}</p>}
            {controls && outside.length > 0 && (
              <div className="mt-1.5 pt-1.5 border-t border-line">
                <MenuRow
                  lead={<Plus size={16} className="flex-none text-dim" aria-hidden />}
                  onClick={() => setAdding(!adding)}
                >
                  Add a wolt
                </MenuRow>
                {adding &&
                  outside.map((w) => (
                    <MenuRow
                      key={w.wolt}
                      lead={<span className="flex-none w-4" aria-hidden />}
                      disabled={busy === w.wolt}
                      onClick={() => void act(w.wolt, () => addGroupWolt(thread, w.wolt)).then(() => setAdding(false))}
                    >
                      {w.wolt}
                    </MenuRow>
                  ))}
              </div>
            )}
            {onRename && (
              <div className="mt-1.5 pt-1.5 border-t border-line">
                <MenuRow
                  lead={<Pencil size={15} className="flex-none text-dim" aria-hidden />}
                  onClick={() => {
                    setOpen(false);
                    onRename();
                  }}
                >
                  Rename this chat
                </MenuRow>
              </div>
            )}
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </div>
  );
}
