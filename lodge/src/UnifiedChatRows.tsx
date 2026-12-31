// Presentational row for Chats mode: one row per wolt uniting its 1:1 sessions, with an optional inline session peek.
import { ChevronDown, ChevronUp } from "lucide-react";
import { preview, type Chat } from "./Home";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import type { State } from "./room";
import {
  chatLifecycle,
  cleanChatPreview,
  explicitChatTitle,
  sessionAgo,
  type EnrichedSession,
} from "./sessionsListModel";
import { dotState } from "./SessionRows";
import { Dot, type DOT } from "./ui/parts";
import { Press } from "./ui/Press";
import type { WoltChatGroup } from "./unifiedChats";

const shownMsg = (chat: Chat) => (cleanChatPreview(preview(chat.last)) ? chat.last : chat.root);

export function UnifiedWoltRow({
  group,
  state,
  ctx,
  selected,
  expanded,
  compact,
  tile,
  creatureOf,
  onOpen,
  onToggleExpand,
  onOpenSubChat,
  onOpenSession,
}: {
  group: WoltChatGroup;
  state: State;
  ctx: Ctx;
  selected: boolean;
  expanded: boolean;
  compact?: boolean;
  tile?: boolean;
  creatureOf: (wolt: string) => string | undefined;
  onOpen: () => void;
  onToggleExpand: () => void;
  onOpenSubChat: (chatId: string) => void;
  onOpenSession?: (wolt: string, sessionName: string) => void;
}) {
  const { wolt, activeChats, activeUnlinked, totalActive, topChat, topLive, topUnlinked, unread, fresh, working } =
    group;
  const dot: keyof typeof DOT | undefined = working ? "working" : totalActive > 0 ? "awake" : undefined;
  const multi = totalActive > 1;
  const avatarSize = compact ? "w-10 h-10" : "w-12 h-12";
  const pad = compact ? "px-3 py-2.5 gap-2.5" : "px-4 py-3 gap-3";
  const nameSize = compact ? "text-body" : "text-reading";
  const bodySize = compact ? "text-ui" : "text-body";

  const topTitle = topChat
    ? explicitChatTitle(topChat, topLive, state.names, state.session_info)
    : topUnlinked?.headline || "";
  const topShown = topChat ? shownMsg(topChat) : undefined;
  const line = topShown ? cleanChatPreview(preview(topShown)) : "";
  const showTitle = Boolean(topTitle && topTitle !== line);
  const topSlug = topLive?.tag || topChat?.tag || topUnlinked?.tag || "";
  const dimmed = totalActive === 0;

  if (tile) {
    const label = multi ? `${wolt} · ${totalActive} active` : [wolt, topSlug].filter(Boolean).join(" · ");
    return (
      <Press
        press="none"
        onClick={onOpen}
        aria-label={fresh ? `${label}: waiting on you` : label}
        title={fresh ? `${label}: waiting on you` : label}
        aria-current={selected ? "true" : undefined}
        className={`relative flex-none w-12 h-12 grid place-items-center rounded-field border-0 cursor-pointer transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash active:bg-wash"}`}
      >
        <span className="relative flex-none w-10 h-10">
          <img
            src={woltFace(wolt, creatureOf(wolt))}
            alt=""
            className={`pixel block w-full h-full object-contain ${working ? "gnaw-img" : ""}`}
          />
          {dot && <Dot state={dot} className="absolute right-0 bottom-0 ring-2 ring-paper" />}
        </span>
        {fresh && (
          <span className="absolute -left-1 top-1/2 -translate-y-1/2 w-1 h-5 rounded-full bg-acc" aria-hidden />
        )}
      </Press>
    );
  }

  return (
    <div className={`border-b border-line ${dimmed ? "opacity-75" : ""}`}>
      <div
        className={`flex items-center ${pad} transition-colors ${selected ? "bg-acc-tab" : "bg-transparent hover:bg-wash"}`}
      >
        <Press
          press="none"
          onClick={onOpen}
          aria-current={selected ? "true" : undefined}
          className="flex-1 min-w-0 flex items-center gap-2.5 border-0 bg-transparent p-0 text-left cursor-pointer"
        >
          <span className={`relative flex-none ${avatarSize}`}>
            <img
              src={woltFace(wolt, creatureOf(wolt))}
              alt=""
              className={`pixel block w-full h-full object-contain ${working ? "gnaw-img" : ""}`}
            />
            {dot && <Dot state={dot} className="absolute right-0 bottom-0 ring-2 ring-paper" />}
          </span>
          <span className="flex-1 min-w-0">
            <span className="flex items-baseline gap-2 min-w-0">
              <b
                className={`flex-none font-mono font-bold ${nameSize} truncate`}
                style={{ color: voiceInk(woltColor(wolt, ctx.wolts)) }}
              >
                {wolt}
              </b>
              {!multi && topSlug && <span className="min-w-0 truncate font-mono text-small text-dim">{topSlug}</span>}
              <small className="ml-auto flex-none text-small text-dim">{sessionAgo(group.lastAt)}</small>
            </span>
            {showTitle && <span className={`block truncate ${bodySize} font-medium text-ink`}>{topTitle}</span>}
            {line ? (
              <span
                className={`flex items-center gap-1.5 min-w-0 ${bodySize} ${fresh ? (showTitle ? "text-ink" : "text-ink font-medium") : "text-dim"}`}
              >
                {multi && topSlug && (
                  <span className="flex-none px-1.5 py-0.5 rounded bg-wash font-mono text-label text-ink-soft">
                    {topSlug}
                  </span>
                )}
                <span className="min-w-0 truncate">
                  {topShown?.kind === "human" ? "You: " : ""}
                  {line}
                </span>
              </span>
            ) : !showTitle ? (
              <span className={`block truncate ${bodySize} text-dim`}>No messages yet</span>
            ) : null}
          </span>
        </Press>

        {multi && (
          <Press
            press="none"
            onClick={onToggleExpand}
            aria-expanded={expanded}
            aria-label={`${totalActive} active ${wolt} sessions`}
            title="Show active sessions"
            className="flex-none inline-flex items-center gap-1 px-2 py-1 rounded-full border border-line bg-panel font-mono text-label font-semibold text-ink-soft hover:border-acc cursor-pointer"
          >
            <Dot state={working ? "working" : "awake"} className="flex-none" />
            <span>{totalActive}</span>
            {expanded ? <ChevronUp size={12} aria-hidden /> : <ChevronDown size={12} aria-hidden />}
          </Press>
        )}

        {unread > 1 ? (
          <span
            title={`${unread} unread`}
            className="flex-none min-w-5 h-5 px-1.5 rounded-full bg-acc text-white font-mono text-label font-bold grid place-items-center"
          >
            {unread}
            <span className="sr-only"> unread</span>
          </span>
        ) : fresh ? (
          <span className="flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />
        ) : null}
      </div>

      {multi && expanded && (
        <div
          data-wolt-sub-sessions={wolt}
          className={`${compact ? "pl-14 pr-3" : "pl-16 pr-4"} pb-2 pt-0.5 flex flex-col gap-1 bg-wash-faint`}
        >
          {activeChats.map(({ chat, live }) => {
            const subTitle = explicitChatTitle(chat, live, state.names, state.session_info);
            const subDot: keyof typeof DOT = dotState(chatLifecycle(chat, live, state));
            return (
              <Press
                key={chat.id}
                press="none"
                onClick={() => onOpenSubChat(chat.id)}
                className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-field border border-line bg-panel hover:border-acc text-left cursor-pointer"
              >
                <Dot state={subDot} className="flex-none" />
                <span className="flex-none font-mono text-caption font-semibold text-ink">
                  {live?.tag || chat.tag || "chat"}
                </span>
                {subTitle && <span className="flex-1 min-w-0 truncate text-small text-dim">{subTitle}</span>}
                {chat.fresh && <span className="ml-auto flex-none w-2 h-2 rounded-full bg-acc" aria-hidden />}
              </Press>
            );
          })}
          {activeUnlinked.map((item: EnrichedSession) => (
            <Press
              key={item.session.name}
              press="none"
              onClick={() => onOpenSession?.(item.session.wolt, item.session.name)}
              className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-field border border-line bg-panel hover:border-acc text-left cursor-pointer"
            >
              <Dot state={item.state === "working" ? "working" : "awake"} className="flex-none" />
              <span className="flex-none font-mono text-caption font-semibold text-ink">{item.tag}</span>
              {item.headline && <span className="flex-1 min-w-0 truncate text-small text-dim">{item.headline}</span>}
            </Press>
          ))}
        </div>
      )}
    </div>
  );
}
