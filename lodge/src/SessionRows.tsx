import type { ReactNode } from "react";
// Presentational row pieces for SessionsList: clean 1:1 chats, groups, active sessions, and earlier sessions.
import { Play } from "lucide-react";
import { preview, type Chat } from "./Home";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import { cleanChatPreview, sessionAgo, type ChatLifecycle, type EnrichedSession } from "./sessionsListModel";
import { Button } from "./ui/Button";
import { Dot, type DOT } from "./ui/parts";
import { Press } from "./ui/Press";

// Three dot states only: working, idle (awake), off.
// the message a row shows: the last one, or how the chat began when the last is only the lodge's own line
const shownMsg = (chat: Chat) => (cleanChatPreview(preview(chat.last)) ? chat.last : chat.root);

export function dotState(s: EnrichedSession["state"] | ChatLifecycle): keyof typeof DOT {
  if (s === "working") return "working";
  if (s === "resting" || s === "waiting") return "awake";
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
  state,
  compact,
}: {
  members: string[];
  creatureOf: (wolt: string) => string | undefined;
  state?: keyof typeof DOT;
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
        {members.length > 2 && (
          <span className="absolute -top-1 -right-1 z-20 min-w-4 h-4 px-1 rounded-full bg-panel border border-line font-mono font-semibold text-tag leading-4 text-center text-dim">
            +{members.length - 2}
          </span>
        )}
        {state && state !== "off" && <Dot state={state} className="absolute right-0 bottom-0 z-20 ring-2 ring-paper" />}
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
      {state && state !== "off" && <Dot state={state} className="absolute right-0 bottom-0 z-20 ring-2 ring-paper" />}
    </span>
  );
}

// A chat as one tile: its face alone, for a bar too narrow for words. Same face, dot and place as its row.
function Tile({
  label,
  selected,
  fresh,
  onClick,
  children,
}: {
  label: string;
  selected: boolean;
  fresh?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-label={fresh ? `${label}: waiting on you` : label}
      title={fresh ? `${label}: waiting on you` : label}
      aria-current={selected ? "true" : undefined}
      className={`relative flex-none w-12 h-12 grid place-items-center rounded-field border-0 cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`}
    >
      {children}
      {fresh && <span className="absolute -left-1 top-1/2 -translate-y-1/2 w-1 h-5 rounded-full bg-acc" aria-hidden />}
    </Press>
  );
}

export function GroupChatRow({
  chat,
  title,
  liveState,
  selected,
  compact,
  tile,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  title: string;
  liveState?: keyof typeof DOT;
  selected: boolean;
  compact?: boolean;
  tile?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const members = chat.group || [];
  const shown = shownMsg(chat);
  const line = cleanChatPreview(preview(shown));
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  if (tile)
    return (
      <Tile label={title || members.join(", ")} selected={selected} fresh={chat.fresh} onClick={onClick}>
        <GroupFaces members={members} creatureOf={creatureOf} state={liveState} compact />
      </Tile>
    );
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center ${pad} border-0 border-b border-line text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`}
    >
      <GroupFaces members={members} creatureOf={creatureOf} state={liveState} compact={compact} />
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2 min-w-0">
          <b className={`flex-1 min-w-0 truncate font-mono font-bold ${nameSize} text-ink`}>
            {title || members.join(", ")}
          </b>
          <small className="flex-none text-small text-dim">{sessionAgo(chat.last.at)}</small>
        </span>
        <span className={`block truncate ${bodySize} ${chat.fresh && line ? "text-ink font-medium" : "text-dim"}`}>
          {line ? (
            <>
              {shown.kind === "human" ? "You: " : shown.wolt ? `${shown.wolt}: ` : ""}
              {line}
            </>
          ) : (
            "No messages yet"
          )}
        </span>
      </span>
      {chat.fresh && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />}
    </Press>
  );
}

function lifecycleLabel(lifecycle?: ChatLifecycle): string {
  if (lifecycle === "frozen") return "history";
  if (lifecycle === "ended") return "ended";
  if (lifecycle === "unconfirmed") return "unconfirmed";
  return "";
}

export function DirectChatRow({
  chat,
  live,
  lifecycle,
  title,
  ctx,
  selected,
  compact,
  tile,
  creatureOf,
  onClick,
}: {
  chat: Chat;
  live?: EnrichedSession;
  lifecycle?: ChatLifecycle;
  title?: string;
  ctx: Ctx;
  selected: boolean;
  compact?: boolean;
  tile?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const effective: ChatLifecycle = lifecycle ?? live?.state ?? "stopped";
  const isLive = Boolean(live) || effective === "working" || effective === "resting";
  const working = effective === "working";
  const needsYou = chat.fresh || live?.state === "waiting";
  const dot: keyof typeof DOT | undefined = working ? "working" : isLive ? "awake" : undefined;
  const badge = lifecycleLabel(effective);
  const dimmed = effective === "frozen" || effective === "ended";
  const shown = shownMsg(chat);
  const line = cleanChatPreview(preview(shown));
  const showTitle = Boolean(title && title !== line);
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  if (tile)
    return (
      <Tile
        label={[chat.wolt, chat.tag, showTitle ? title : ""].filter(Boolean).join(" · ")}
        selected={selected}
        fresh={needsYou}
        onClick={onClick}
      >
        <Avatar src={woltFace(chat.wolt, creatureOf(chat.wolt))} state={dot} busy={working} compact />
      </Tile>
    );
  return (
    <Press
      press="none"
      onClick={onClick}
      aria-current={selected ? "true" : undefined}
      className={`w-full flex items-center ${pad} border-0 border-b border-line text-left cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"} ${dimmed ? "opacity-75" : ""}`}
    >
      <Avatar src={woltFace(chat.wolt, creatureOf(chat.wolt))} state={dot} busy={working} compact={compact} />
      <span className="flex-1 min-w-0">
        <span className="flex items-baseline gap-2 min-w-0">
          <b
            className={`flex-none font-mono font-bold ${nameSize} truncate`}
            style={{ color: voiceInk(woltColor(chat.wolt, ctx.wolts)) }}
          >
            {chat.wolt}
          </b>
          {chat.tag && <span className="min-w-0 truncate font-mono text-small text-dim">{chat.tag}</span>}
          {badge && (
            <span className="flex-none px-1.5 py-0.5 rounded bg-wash font-mono text-label text-dim">{badge}</span>
          )}
          <small className="ml-auto flex-none text-small text-dim">{sessionAgo(chat.last.at)}</small>
        </span>
        {showTitle && <span className={`block truncate ${bodySize} font-medium text-ink`}>{title}</span>}
        {line ? (
          <span
            className={`block truncate ${bodySize} ${chat.fresh ? (showTitle ? "text-ink" : "text-ink font-medium") : "text-dim"}`}
          >
            {shown.kind === "human" ? "You: " : ""}
            {line}
          </span>
        ) : !showTitle ? (
          <span className={`block truncate ${bodySize} text-dim`}>No messages yet</span>
        ) : null}
      </span>
      {needsYou && <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />}
    </Press>
  );
}

export function LiveSessionRow({
  item,
  ctx,
  selected,
  compact,
  tile,
  creatureOf,
  onClick,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  selected: boolean;
  compact?: boolean;
  tile?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onClick: () => void;
}) {
  const color = woltColor(item.session.wolt, ctx.wolts);
  const rawPreview = item.chat ? cleanChatPreview(preview(shownMsg(item.chat))) : "";
  const titleLine = item.headline;
  const showDistinctPreview = Boolean(rawPreview && rawPreview !== titleLine);
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  const dot: keyof typeof DOT = item.state === "working" ? "working" : "awake";
  const needsYou = item.unread > 0 || item.state === "waiting";

  if (tile)
    return (
      <Tile
        label={[item.session.wolt, item.tag, titleLine].filter(Boolean).join(" · ")}
        selected={selected}
        fresh={needsYou}
        onClick={onClick}
      >
        <Avatar
          src={woltFace(item.session.wolt, creatureOf(item.session.wolt))}
          state={dot}
          busy={item.state === "working"}
          compact
        />
      </Tile>
    );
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
          <b className={`flex-none font-mono font-bold ${nameSize} truncate`} style={{ color: voiceInk(color) }}>
            {item.session.wolt}
          </b>
          <span className="min-w-0 truncate font-mono text-small text-dim">{item.tag}</span>
          <small className="ml-auto flex-none text-small text-dim">{sessionAgo(item.lastAt)}</small>
        </span>

        {item.shadow ? (
          titleLine ? (
            <span className={`block truncate ${bodySize} font-medium text-ink`}>{titleLine}</span>
          ) : (
            <span className={`block truncate ${bodySize} text-dim`}>No messages yet</span>
          )
        ) : showDistinctPreview ? (
          <>
            <span className={`block truncate ${bodySize} font-medium text-ink`}>{titleLine}</span>
            <span className={`block truncate ${bodySize} ${item.unread ? "text-ink" : "text-dim"}`}>{rawPreview}</span>
          </>
        ) : (
          <span
            className={`block truncate ${bodySize} ${item.unread && rawPreview ? "text-ink font-medium" : "text-dim"}`}
          >
            {rawPreview || titleLine || "No messages yet"}
          </span>
        )}
      </span>
      {needsYou && (
        <>
          <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />
          <span className="sr-only">waiting on you</span>
        </>
      )}
    </Press>
  );
}

export function EarlierSessionRow({
  item,
  ctx,
  resuming,
  compact,
  creatureOf,
  onOpen,
  onResume,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  resuming: boolean;
  compact?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onOpen?: () => void;
  onResume: () => void;
}) {
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";
  const canResume = item.session.openable !== false;
  return (
    <div className={`flex items-center ${pad} border-b border-line opacity-80 hover:opacity-100 hover:bg-wash`}>
      <Press
        press="none"
        onClick={onOpen}
        className="flex-1 min-w-0 flex items-center gap-2.5 border-0 bg-transparent p-0 text-left cursor-pointer"
      >
        <Avatar src={woltFace(item.session.wolt, creatureOf(item.session.wolt))} compact={compact} />
        <span className="flex-1 min-w-0">
          <span className="flex items-baseline gap-2">
            <b
              className={`font-mono font-bold ${nameSize} truncate`}
              style={{ color: voiceInk(woltColor(item.session.wolt, ctx.wolts)) }}
            >
              {item.session.wolt}
            </b>
            <span className="font-mono text-small text-dim truncate">{item.tag}</span>
            <small className="ml-auto flex-none text-small text-dim">{sessionAgo(item.lastAt)}</small>
          </span>
          <span className={`block truncate ${bodySize} text-dim`}>{item.headline || "No messages yet"}</span>
        </span>
      </Press>
      {canResume && (
        <Button size="sm" tone="plain" icon={<Play size={13} aria-hidden />} disabled={resuming} onClick={onResume}>
          Resume
        </Button>
      )}
    </div>
  );
}
