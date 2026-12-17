// Presentational row pieces for SessionsList: Telegram-style readability with big crisp avatars, full-width dividers,
// 15px/14px hierarchy on phone (matching Home.tsx), and clean session rows without jargon.
import { Play, SquareTerminal } from "lucide-react";
import { preview, type Chat } from "./Home";
import { woltColor, woltFace, type Ctx } from "./Message";
import { cleanPreview, sessionAgo, type EnrichedSession } from "./sessionsListModel";
import { Button } from "./ui/Button";
import { Dot, type DOT } from "./ui/parts";
import { Press } from "./ui/Press";

export function dotState(s: EnrichedSession["state"]): keyof typeof DOT {
  if (s === "waiting") return "waiting";
  if (s === "working") return "working";
  if (s === "resting") return "resting";
  return "off";
}

function Avatar({
  src,
  state,
  busy,
  compact,
}: {
  src: string;
  state?: keyof typeof DOT;
  busy?: boolean;
  compact?: boolean;
}) {
  const size = compact ? "w-10 h-10" : "w-12 h-12";
  return (
    <span className={`relative flex-none ${size}`}>
      <img src={src} alt="" className={`pixel block w-full h-full object-contain ${busy ? "gnaw-img" : ""}`} />
      {state && state !== "off" && <Dot state={state} className="absolute right-0 bottom-0 ring-2 ring-paper" />}
    </span>
  );
}

function GroupFaces({
  members,
  creatureOf,
  compact,
}: {
  members: string[];
  creatureOf: (wolt: string) => string | undefined;
  compact?: boolean;
}) {
  if (compact) {
    return (
      <span className="relative flex-none w-10 h-10">
        {members.slice(0, 2).map((w, i) => (
          <img
            key={w}
            src={woltFace(w, creatureOf(w))}
            alt=""
            className={`pixel absolute top-1/2 -translate-y-1/2 w-6 h-6 rounded-full bg-paper ring-2 ring-paper ${i ? "left-4" : "left-0 z-10"}`}
          />
        ))}
      </span>
    );
  }
  return (
    <span className="relative flex-none w-12 h-12">
      {members.slice(0, 3).map((w, i) => (
        <img
          key={w}
          src={woltFace(w, creatureOf(w))}
          alt=""
          className={`pixel absolute w-8 h-8 rounded-full bg-paper ring-2 ring-paper ${["left-0 top-0", "right-0 top-2", "left-2 bottom-0"][i]}`}
        />
      ))}
    </span>
  );
}

export function GroupChatRow({
  chat,
  title,
  selected,
  compact,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  title: string;
  selected: boolean;
  compact?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const members = chat.group || [];
  const line = cleanPreview(preview(chat.last));
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={chatRowStyle(selected, compact)}
    >
      <GroupFaces members={members} creatureOf={creatureOf} compact={compact} />
      <ChatSummary
        title={title || members.join(", ")}
        badge={`group · ${members.length}`}
        at={chat.last.at}
        line={`${chat.last.kind === "human" ? "You: " : chat.last.wolt ? `${chat.last.wolt}: ` : ""}${line}`}
        fresh={chat.fresh}
        compact={compact}
      />
    </Press>
  );
}
export function chatRowStyle(selected = false, compact = false) {
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  return `w-full flex items-center ${pad} border-0 border-b border-line text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`;
}
export function ChatSummary({
  title,
  badge,
  line,
  fresh,
  compact,
  at,
}: {
  title: string;
  badge: string;
  line: string;
  fresh?: boolean;
  compact?: boolean;
  at?: number;
}) {
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  return (
    <>
      {" "}
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2 min-w-0">
          <b className={`min-w-0 truncate font-mono font-bold ${nameSize} text-ink`}>{title}</b>
          <span className="flex-none font-mono text-small text-dim">{badge}</span>
          {at && <small className="ml-auto flex-none text-small text-dim">{sessionAgo(at)}</small>}
        </span>
        <span className={`block truncate ${bodySize} ${fresh ? "text-ink font-medium" : "text-dim"}`}>{line}</span>
      </span>
      {fresh && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />}
    </>
  );
}
export function DirectChatRow({
  chat,
  live,
  title,
  ctx,
  selected,
  compact,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  live?: EnrichedSession;
  title?: string;
  ctx: Ctx;
  selected: boolean;
  compact?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const waiting = chat.fresh && chat.last.kind === "wolt";
  const working = live?.state === "working";
  const dot = waiting ? "waiting" : working ? "working" : undefined;
  const line = cleanPreview(preview(chat.last));
  const showTitle = Boolean(title && title !== line);
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center ${pad} border-0 border-b border-line text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`}
    >
      <Avatar src={woltFace(chat.wolt, creatureOf(chat.wolt))} state={dot} busy={working} compact={compact} />
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2 min-w-0">
          <b
            className={`flex-none font-mono font-bold ${nameSize} truncate`}
            style={{ color: woltColor(chat.wolt, ctx.wolts) }}
          >
            {chat.wolt}
          </b>
          {chat.tag && <span className="min-w-0 truncate font-mono text-small text-dim">{chat.tag}</span>}
          <small className="ml-auto flex-none text-small text-dim">{sessionAgo(chat.last.at)}</small>
        </span>
        {showTitle && <span className={`block truncate ${bodySize} font-medium text-ink`}>{title}</span>}
        <span
          className={`block truncate ${bodySize} ${chat.fresh ? (showTitle ? "text-ink" : "text-ink font-medium") : "text-dim"}`}
        >
          {chat.last.kind === "human" ? "You: " : ""}
          {line}
        </span>
      </span>
      {chat.fresh && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />}
    </Press>
  );
}

export function LiveSessionRow({
  item,
  ctx,
  selected,
  compact,
  creatureOf,
  onClick,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  selected: boolean;
  compact?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const color = woltColor(item.session.wolt, ctx.wolts);
  const rawPreview = item.chat ? cleanPreview(preview(item.chat.last)) : "";
  const titleLine = item.headline;
  const showDistinctPreview = Boolean(rawPreview && rawPreview !== titleLine);
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  const dot = item.state === "working" || item.state === "waiting" ? dotState(item.state) : undefined;

  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center ${pad} border-0 border-b border-line text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`}
    >
      <Avatar
        src={woltFace(item.session.wolt, creatureOf(item.session.wolt))}
        state={dot}
        busy={item.state === "working"}
        compact={compact}
      />
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2 min-w-0">
          <b className={`flex-none font-mono font-bold ${nameSize} truncate`} style={{ color }}>
            {item.session.wolt}
          </b>
          <span className="min-w-0 truncate font-mono text-small text-dim">{item.tag}</span>
          <small className="ml-auto flex-none text-small text-dim">{sessionAgo(item.lastAt)}</small>
        </span>

        {item.shadow ? (
          titleLine ? (
            <span className={`block truncate ${bodySize} font-medium text-ink`}>{titleLine}</span>
          ) : (
            <span className={`flex items-center gap-1.5 ${bodySize} text-dim`}>
              <SquareTerminal size={14} className="flex-none" />
              <span className="truncate">Live session</span>
            </span>
          )
        ) : showDistinctPreview ? (
          <>
            <span className={`block truncate ${bodySize} font-medium text-ink`}>{titleLine}</span>
            <span className={`block truncate ${bodySize} ${item.unread ? "text-ink" : "text-dim"}`}>{rawPreview}</span>
          </>
        ) : (
          <span className={`block truncate ${bodySize} ${item.unread ? "text-ink font-medium" : "text-dim"}`}>
            {rawPreview || titleLine}
          </span>
        )}
      </span>
      {item.unread > 0 && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />}
    </Press>
  );
}

export function EarlierSessionRow({
  item,
  ctx,
  resuming,
  compact,
  creatureOf,
  onResume,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  resuming: boolean;
  compact?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onResume: () => void;
}) {
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  return (
    <div className={`flex items-center ${pad} border-b border-line opacity-80 hover:opacity-100`}>
      <Avatar src={woltFace(item.session.wolt, creatureOf(item.session.wolt))} compact={compact} />
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2">
          <b
            className={`font-mono font-bold ${nameSize} truncate`}
            style={{ color: woltColor(item.session.wolt, ctx.wolts) }}
          >
            {item.session.wolt}
          </b>
          <span className="font-mono text-small text-dim truncate">{item.tag}</span>
          <small className="ml-auto flex-none text-small text-dim">{sessionAgo(item.lastAt)}</small>
        </div>
        <span className={`block truncate ${bodySize} text-dim`}>{item.headline || "Stopped session"}</span>
      </div>
      <Button size="sm" tone="plain" icon={<Play size={13} />} disabled={resuming} onClick={onResume}>
        Resume
      </Button>
    </div>
  );
}
