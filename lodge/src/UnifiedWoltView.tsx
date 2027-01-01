// Shared per-wolt unified chat view used by both mobile (App.tsx) and desktop tabs (Dock.tsx).
// Keeps every message, read cursor, and outgoing send bound to its real underlying 1:1 session chat.
import { useEffect, useMemo, type ReactNode } from "react";
import type { Chat } from "./Home";
import type { Msg, State } from "./room";
import { ChatContinuationFooter } from "./ChatSessionBar";
import { WoltSessionStrip, WoltTargetBar } from "./UnifiedChatControls";
import {
  buildUnifiedWoltTimeline,
  chatSessionName,
  unreadDirectChatsForWolt,
  type UnifiedMsgMeta,
} from "./unifiedChats";

export function UnifiedWoltView({
  wolt,
  focusChatId,
  targetChatId,
  state,
  chats,
  replies,
  onFocusChat,
  onTargetChat,
  onOpenThread,
  onNewSession,
  onMarkRead,
  renderFocusBar,
  renderFeed,
  renderComposer,
  hideComposer,
}: {
  wolt: string;
  focusChatId: string | null;
  targetChatId: string;
  state: State;
  chats: Chat[];
  replies: Map<string, Msg[]>;
  onFocusChat: (chatId: string | null) => void;
  onTargetChat: (chatId: string) => void;
  onOpenThread: (chatId: string) => void;
  onNewSession: (opts: { wolt: string; fromThread?: string; fromSession?: string }) => void;
  onMarkRead?: (chatId: string, lastN: number) => void;
  renderFocusBar?: (focusChat: Chat, sessionName: string) => ReactNode;
  renderFeed: (opts: {
    list: Msg[];
    place: string;
    focusChat?: Chat;
    unifiedMeta?: Map<string, UnifiedMsgMeta>;
    targetThreadId?: string;
    onPickSession?: (chatId: string) => void;
  }) => ReactNode;
  renderComposer: (targetChat: Chat) => ReactNode;
  hideComposer?: boolean;
}) {
  const timeline = useMemo(() => buildUnifiedWoltTimeline(wolt, chats, replies, state), [wolt, chats, replies, state]);

  const allDirect = useMemo(() => {
    const map = new Map<string, Chat>();
    for (const a of timeline.activeChats) map.set(a.chat.id, a.chat);
    for (const c of timeline.recentChats) map.set(c.id, c);
    return map;
  }, [timeline.activeChats, timeline.recentChats]);

  const focusChat = focusChatId ? allDirect.get(focusChatId) : undefined;
  const effectiveTargetId = focusChat
    ? focusChat.id
    : targetChatId && allDirect.has(targetChatId)
      ? targetChatId
      : timeline.defaultTargetChatId;
  const targetChat = effectiveTargetId ? allDirect.get(effectiveTargetId) : undefined;

  // Read receipts: viewing All marks unread direct sessions of this wolt read; focusing one marks only that session.
  useEffect(() => {
    if (!onMarkRead) return;
    if (focusChat) {
      const list = replies.get(focusChat.id);
      const last = list?.length ? list.at(-1) : focusChat.root;
      if (last && focusChat.fresh) onMarkRead(focusChat.id, last.n);
      return;
    }
    for (const item of unreadDirectChatsForWolt(wolt, chats, replies)) {
      onMarkRead(item.chatId, item.lastN);
    }
  }, [wolt, focusChat, chats, replies, onMarkRead]);

  const focusSession = focusChat ? chatSessionName(focusChat, replies, state) : "";
  const targetSession = targetChat ? chatSessionName(targetChat, replies, state) : "";

  const handleNewSession = () => {
    const refChat = focusChat || targetChat;
    onNewSession({
      wolt,
      fromThread: refChat?.id,
      fromSession: focusChat ? focusSession : targetSession,
    });
  };

  const feedList = focusChat ? [focusChat.root, ...(replies.get(focusChat.id) || [])] : timeline.messages;
  const feedPlace = focusChat ? focusChat.id : `wolt:${wolt}`;
  const showUnifiedDividers = !focusChat && timeline.activeChats.length + timeline.recentChats.length > 1;

  return (
    <div className="flex-1 min-w-0 min-h-0 flex flex-col bg-paper text-ink">
      <WoltSessionStrip
        wolt={wolt}
        activeChats={timeline.activeChats}
        recentChats={timeline.recentChats}
        focusChatId={focusChat?.id || null}
        state={state}
        replies={replies}
        onSelectFocus={onFocusChat}
        onNewSession={handleNewSession}
      />
      {focusChat && renderFocusBar?.(focusChat, focusSession)}
      {renderFeed({
        list: feedList,
        place: feedPlace,
        focusChat,
        unifiedMeta: showUnifiedDividers ? timeline.msgMeta : undefined,
        targetThreadId: effectiveTargetId,
        onPickSession: showUnifiedDividers
          ? (chatId) => {
              onTargetChat(chatId);
            }
          : undefined,
      })}
      {focusChat && (
        <ChatContinuationFooter
          thread={focusChat.id}
          wolt={wolt}
          state={state}
          onOpenThread={(id) => {
            if (allDirect.has(id)) onFocusChat(id);
            else onOpenThread(id);
          }}
        />
      )}
      {!hideComposer && !focusChat && (
        <WoltTargetBar
          wolt={wolt}
          targetChatId={effectiveTargetId}
          activeChats={timeline.activeChats}
          recentChats={timeline.recentChats}
          state={state}
          replies={replies}
          onSelectTarget={onTargetChat}
          onFocusSession={(id) => onFocusChat(id)}
          onNewSession={handleNewSession}
        />
      )}
      {!hideComposer && targetChat && <div className="flex-none relative">{renderComposer(targetChat)}</div>}
    </div>
  );
}
