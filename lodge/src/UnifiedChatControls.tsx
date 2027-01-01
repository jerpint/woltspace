// Controls for Chats mode (per-wolt unified threads): top session chip strip, composer target bar + picker sheet,
// and tappable session divider pills inside the merged timeline.
import { ChevronDown, Plus, X } from "lucide-react";
import { useState } from "react";
import type { Chat } from "./Home";
import type { Msg, State } from "./room";
import { dotState } from "./SessionRows";
import { chatLifecycle, explicitChatTitle } from "./sessionsListModel";
import { Button, IconButton } from "./ui/Button";
import { Dot, type DOT } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";
import { Sheet } from "./ui/Sheet";
import { chatSessionTag, type ActiveDirectChat, type UnifiedMsgMeta } from "./unifiedChats";

function sessionStatusLabel(lifecycle: ReturnType<typeof chatLifecycle>): string {
  if (lifecycle === "frozen") return "history";
  if (lifecycle === "ended") return "ended";
  if (lifecycle === "unconfirmed") return "unconfirmed";
  if (lifecycle === "stopped") return "stopped";
  return "";
}

export function WoltSessionStrip({
  wolt,
  activeChats,
  recentChats,
  focusChatId,
  state,
  replies,
  onSelectFocus,
  onNewSession,
}: {
  wolt: string;
  activeChats: ActiveDirectChat[];
  recentChats: Chat[];
  focusChatId: string | null;
  state: State;
  replies: Map<string, Msg[]>;
  onSelectFocus: (chatId: string | null) => void;
  onNewSession: () => void;
}) {
  const showStrip = activeChats.length >= 2 || Boolean(focusChatId);
  if (!showStrip) return null;

  const focusedRecent =
    focusChatId && !activeChats.some((a) => a.chat.id === focusChatId)
      ? recentChats.find((c) => c.id === focusChatId)
      : undefined;

  return (
    <div
      data-wolt-session-strip
      className="flex-none flex items-center gap-1.5 px-3 py-1.5 border-b border-line bg-pane-head overflow-x-auto [scrollbar-width:none]"
    >
      <Pill on={!focusChatId} onClick={() => onSelectFocus(null)} title={`All ${wolt} sessions`}>
        All
      </Pill>

      {activeChats.map(({ chat, live }) => {
        const tag = chatSessionTag(chat, live, replies, state);
        const lifecycle = chatLifecycle(chat, live, state);
        const dot: keyof typeof DOT = dotState(lifecycle);
        const title = explicitChatTitle(chat, live, state.names, state.session_info);
        return (
          <Pill
            key={chat.id}
            on={focusChatId === chat.id}
            onClick={() => onSelectFocus(chat.id)}
            title={title ? `${tag} · ${title}` : tag}
            icon={<Dot state={dot} className="flex-none" />}
          >
            <span>{tag}</span>
            {chat.fresh && focusChatId !== chat.id && (
              <span className="flex-none w-1.5 h-1.5 rounded-full bg-acc" aria-hidden />
            )}
          </Pill>
        );
      })}

      {focusedRecent && (
        <Pill on onClick={() => onSelectFocus(focusedRecent.id)} icon={<Dot state="off" className="flex-none" />}>
          {chatSessionTag(focusedRecent, undefined, replies, state)}
        </Pill>
      )}

      <Pill
        onClick={onNewSession}
        title={`Start a new session with ${wolt}`}
        icon={<Plus size={12} className="flex-none" aria-hidden />}
      >
        New
      </Pill>
    </div>
  );
}

export function WoltTargetBar({
  wolt,
  targetChatId,
  activeChats,
  recentChats,
  state,
  replies,
  onSelectTarget,
  onFocusSession,
  onNewSession,
}: {
  wolt: string;
  targetChatId: string;
  activeChats: ActiveDirectChat[];
  recentChats: Chat[];
  state: State;
  replies: Map<string, Msg[]>;
  onSelectTarget: (chatId: string) => void;
  onFocusSession: (chatId: string) => void;
  onNewSession: () => void;
}) {
  const [open, setOpen] = useState(false);

  const activeHit = activeChats.find((a) => a.chat.id === targetChatId);
  const recentHit = activeHit ? undefined : recentChats.find((c) => c.id === targetChatId);
  const targetChat = activeHit?.chat || recentHit || activeChats[0]?.chat || recentChats[0];

  // Single active session targeting itself needs no extra routing bar above the composer.
  const needsBar = activeChats.length >= 2 || Boolean(recentHit) || !targetChat;
  if (!needsBar) return null;

  const targetLive = activeHit?.live;
  const targetTag = targetChat ? chatSessionTag(targetChat, targetLive, replies, state) : "new session";
  const targetTitle = targetChat ? explicitChatTitle(targetChat, targetLive, state.names, state.session_info) : "";
  const targetLifecycle = targetChat ? chatLifecycle(targetChat, targetLive, state) : "stopped";
  const targetDot: keyof typeof DOT = targetChat ? dotState(targetLifecycle) : "off";
  const targetNote = targetChat ? sessionStatusLabel(targetLifecycle) : "";

  return (
    <>
      <div className="flex-none px-3 pt-2 bg-pane-head border-t border-line">
        <Press
          press="none"
          data-wolt-target-bar
          onClick={() => setOpen(true)}
          aria-label={`Sending to ${targetTag}. Switch target session`}
          className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-field border border-line bg-panel hover:border-acc text-left cursor-pointer"
        >
          <span className="flex-none font-mono text-label font-semibold text-dim">To:</span>
          <Dot state={targetDot} className="flex-none" />
          <span className="flex-none font-mono text-caption font-semibold text-ink">{targetTag}</span>
          {(targetTitle || targetNote) && (
            <span className="flex-1 min-w-0 truncate text-small text-dim">{`· ${targetTitle || targetNote}`}</span>
          )}
          <span className="ml-auto flex-none inline-flex items-center gap-0.5 font-mono text-label font-semibold text-acc">
            <span>Switch</span>
            <ChevronDown size={13} aria-hidden />
          </span>
        </Press>
      </div>

      {open && (
        <Sheet
          label={`Choose ${wolt} session`}
          onClose={() => setOpen(false)}
          z="var(--z-index-sheet)"
          size="fit"
          bare
          still
        >
          {(bye) => (
            <>
              <div className="flex-none px-4 pt-3 pb-2 flex items-center gap-2 border-b border-line">
                <div className="flex-1 min-w-0">
                  <div className="font-mono text-ui font-semibold text-ink">{`Send to which ${wolt} session?`}</div>
                  <div className="text-small text-dim">
                    Messages go to one session. Use Focus to view a session on its own.
                  </div>
                </div>
                <IconButton press="none" label="Close" size="md" icon={<X size={18} aria-hidden />} onClick={bye} />
              </div>

              <div className="flex-1 min-h-0 overflow-y-auto px-4 py-3 flex flex-col gap-2">
                {activeChats.map(({ chat, live }) => {
                  const tag = chatSessionTag(chat, live, replies, state);
                  const title = explicitChatTitle(chat, live, state.names, state.session_info);
                  const lifecycle = chatLifecycle(chat, live, state);
                  const selected = chat.id === targetChat?.id;
                  return (
                    <div
                      key={chat.id}
                      className={`flex items-center gap-2 px-3 py-2 rounded-field border ${selected ? "border-acc bg-acc-soft" : "border-line bg-paper"}`}
                    >
                      <Press
                        press="none"
                        onClick={() => {
                          onSelectTarget(chat.id);
                          bye();
                        }}
                        className="flex-1 min-w-0 flex items-center gap-2.5 border-0 bg-transparent p-0 text-left cursor-pointer"
                      >
                        <Dot state={dotState(lifecycle)} className="flex-none" />
                        <span className="flex-1 min-w-0">
                          <span className="flex items-center gap-1.5 font-mono text-caption font-semibold text-ink">
                            <span>{tag}</span>
                            {selected && <span className="text-label text-acc">· active target</span>}
                          </span>
                          {title && <span className="block truncate text-small text-dim">{title}</span>}
                        </span>
                      </Press>
                      <Button
                        size="sm"
                        tone="plain"
                        press="none"
                        onClick={() => {
                          onFocusSession(chat.id);
                          bye();
                        }}
                      >
                        Focus
                      </Button>
                    </div>
                  );
                })}

                <Press
                  press="none"
                  onClick={() => {
                    bye();
                    onNewSession();
                  }}
                  className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-field border border-dashed border-acc bg-acc-mine text-left cursor-pointer"
                >
                  <Plus size={15} className="flex-none text-acc" aria-hidden />
                  <span className="flex-1 min-w-0">
                    <span className="block font-mono text-caption font-semibold text-acc">{`New ${wolt} session`}</span>
                    <span className="block text-small text-dim">Start a fresh isolated session and pick its model</span>
                  </span>
                </Press>

                {recentChats.length > 0 && (
                  <>
                    <div className="pt-2 font-mono text-label uppercase tracking-wider text-dim">Recent sessions</div>
                    {recentChats.slice(0, 10).map((chat) => {
                      const tag = chatSessionTag(chat, undefined, replies, state);
                      const title = explicitChatTitle(chat, undefined, state.names, state.session_info);
                      const lifecycle = chatLifecycle(chat, undefined, state);
                      const badge = sessionStatusLabel(lifecycle);
                      const selected = chat.id === targetChat?.id;
                      return (
                        <div
                          key={chat.id}
                          className={`flex items-center gap-2 px-3 py-2 rounded-field border ${selected ? "border-acc bg-acc-soft" : "border-line bg-paper"}`}
                        >
                          <Press
                            press="none"
                            onClick={() => {
                              onSelectTarget(chat.id);
                              bye();
                            }}
                            className="flex-1 min-w-0 flex items-center gap-2.5 border-0 bg-transparent p-0 text-left cursor-pointer"
                          >
                            <Dot state="off" className="flex-none" />
                            <span className="flex-1 min-w-0">
                              <span className="flex items-center gap-1.5 font-mono text-caption font-semibold text-ink">
                                <span>{tag}</span>
                                {badge && <span className="text-label text-dim">{`· ${badge}`}</span>}
                              </span>
                              {title && <span className="block truncate text-small text-dim">{title}</span>}
                            </span>
                          </Press>
                          <Button
                            size="sm"
                            tone="plain"
                            press="none"
                            onClick={() => {
                              onFocusSession(chat.id);
                              bye();
                            }}
                          >
                            Focus
                          </Button>
                        </div>
                      );
                    })}
                  </>
                )}
              </div>
            </>
          )}
        </Sheet>
      )}
    </>
  );
}

export function SessionDividerPill({
  meta,
  targeted,
  compact,
  onPick,
}: {
  meta: UnifiedMsgMeta;
  targeted: boolean;
  compact?: boolean;
  onPick: (chatId: string) => void;
}) {
  const status = sessionStatusLabel(meta.lifecycle);
  const sub = meta.title || status;
  return (
    <div data-session-divider={meta.chatId} className={`flex items-center gap-2 px-3 ${compact ? "my-1.5" : "my-2.5"}`}>
      <span className="flex-1 h-px bg-line" aria-hidden />
      <Press
        press="none"
        onClick={() => onPick(meta.chatId)}
        title={`Tap to send to ${meta.tag}`}
        className={`inline-flex items-center gap-1.5 max-w-full px-2.5 py-0.5 rounded-full border font-mono text-label cursor-pointer transition-colors ${
          targeted
            ? "border-acc bg-acc-soft text-ink"
            : "border-line bg-panel text-ink-soft hover:border-acc hover:text-ink"
        }`}
      >
        <Dot state={dotState(meta.lifecycle)} className="flex-none" />
        <span className="flex-none font-semibold text-ink">{meta.tag}</span>
        {sub && <span className="min-w-0 truncate text-dim">{`· ${sub}`}</span>}
      </Press>
      <span className="flex-1 h-px bg-line" aria-hidden />
    </div>
  );
}
