// Chats-mode list controls and section rendering for SessionsList, kept separate so SessionsList stays under 20 KB.
import { PanelLeftClose, Search, SquarePen, X } from "lucide-react";
import { useEffect, useState } from "react";
import { GentleButton } from "./GentleButton";
import type { Ctx } from "./Message";
import type { State } from "./room";
import { GroupChatRow } from "./SessionRows";
import type { EnrichedSession } from "./sessionsListModel";
import { threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { Switch } from "./ui/Switch";
import { UnifiedWoltRow } from "./UnifiedChatRows";
import { LIST_MODE_EVENT, readListMode, writeListMode, type ListMode, type UnifiedListEntry } from "./unifiedChats";

const MODE_OPTIONS: Array<{ value: ListMode; label: string; title: string }> = [
  { value: "sessions", label: "Sessions", title: "One row per session and group" },
  { value: "chats", label: "Chats", title: "One chat per wolt; groups stay separate" },
];

export function useListMode(): [ListMode, (mode: ListMode) => void] {
  const [mode, setModeState] = useState<ListMode>(readListMode);
  useEffect(() => {
    const on = (e: Event) => {
      const next = (e as CustomEvent<ListMode>).detail;
      if (next === "sessions" || next === "chats") setModeState(next);
    };
    window.addEventListener(LIST_MODE_EVENT, on);
    return () => window.removeEventListener(LIST_MODE_EVENT, on);
  }, []);
  const setMode = (next: ListMode) => {
    setModeState(next);
    writeListMode(next);
  };
  return [mode, setMode];
}

export function ListModeBar({
  mode,
  onChange,
  embedded,
}: {
  mode: ListMode;
  onChange: (mode: ListMode) => void;
  embedded?: boolean;
}) {
  return (
    <div
      data-list-mode-bar
      className={`flex-none flex items-center justify-between gap-2 ${embedded ? "px-4 pb-2" : "px-3 py-1.5 border-b border-line"}`}
    >
      <Switch label="Chat list mode" size="sm" value={mode} options={MODE_OPTIONS} onChange={onChange} />
      <span className="min-w-0 truncate font-mono text-label text-dim">
        {mode === "chats" ? "By wolt · groups separate" : "One row per session"}
      </span>
    </div>
  );
}

export function SessionsListControls({
  query,
  onQuery,
  noSearch,
  embedded,
  onSearch,
  onNew,
  onCollapse,
  showMode,
  mode,
  onMode,
}: {
  query: string;
  onQuery: (q: string) => void;
  noSearch?: boolean;
  embedded?: boolean;
  onSearch?: () => void;
  onNew?: () => void;
  onCollapse?: () => void;
  showMode?: boolean;
  mode: ListMode;
  onMode: (m: ListMode) => void;
}) {
  const bar = noSearch ? (
    <div className="flex-none flex items-center gap-1 pl-3 pr-2 py-2 border-b border-line">
      {onSearch ? (
        <GentleButton
          type="button"
          data-chat-search
          aria-label="Search chats, wolts and commands"
          onClick={onSearch}
          className="flex-1 min-w-0 h-8 flex items-center gap-2 px-2.5 rounded-field bg-panel border border-line text-dim hover:border-acc cursor-pointer transition-colors"
        >
          <Search size={14} className="flex-none" aria-hidden />
          <span className="flex-1 min-w-0 truncate text-left text-body">Search</span>
          <kbd className="flex-none font-mono text-caption">⌘K</kbd>
        </GentleButton>
      ) : (
        <span className="flex-1 font-mono font-semibold text-meta tracking-wider uppercase text-dim">Chats</span>
      )}
      {onNew && (
        <IconButton
          label="New chat"
          size="sm"
          tone="plain"
          icon={<SquarePen size={16} aria-hidden />}
          onClick={onNew}
        />
      )}
    </div>
  ) : (
    <div className={`flex-none ${embedded ? "px-4 pt-3 pb-2" : "px-3 py-2 border-b border-line"} flex flex-col gap-2`}>
      <div className="flex items-center gap-1.5">
        <label
          className={`flex-1 min-w-0 flex items-center gap-2 ${embedded ? "h-11 px-3 rounded-xl" : "h-9 px-2.5 rounded-field"} bg-panel border border-line focus-within:border-acc`}
        >
          <Search size={embedded ? 17 : 15} className="text-dim flex-none" aria-hidden />
          <input
            data-chat-search
            type="search"
            aria-label="Search chats"
            value={query}
            onChange={(e) => onQuery(e.target.value)}
            placeholder="Search"
            className={`flex-1 min-w-0 border-0 outline-0 bg-transparent ${embedded ? "text-lead" : "text-body"} text-ink`}
          />
          {query && (
            <IconButton
              press="none"
              label="Clear search"
              size="sm"
              tone="plain"
              icon={<X size={embedded ? 16 : 14} aria-hidden />}
              onClick={() => onQuery("")}
            />
          )}
        </label>
        {!embedded && onNew && (
          <IconButton
            label="New chat"
            size="sm"
            tone="outline"
            icon={<SquarePen size={16} aria-hidden />}
            onClick={onNew}
          />
        )}
        {!embedded && onCollapse && (
          <IconButton
            label="Collapse the list"
            size="sm"
            tone="outline"
            icon={<PanelLeftClose size={16} aria-hidden />}
            onClick={onCollapse}
          />
        )}
      </div>
    </div>
  );

  return (
    <>
      {bar}
      {showMode && <ListModeBar mode={mode} onChange={onMode} embedded={embedded} />}
    </>
  );
}

export function UnifiedEntryList({
  entries,
  state,
  ctx,
  current,
  currentWolt,
  compact,
  tile,
  liveByGroupId,
  creatureOf,
  onOpenChat,
  onOpenWoltChat,
  onOpenSession,
}: {
  entries: UnifiedListEntry[];
  state: State;
  ctx: Ctx;
  current?: string;
  currentWolt?: string;
  compact?: boolean;
  tile?: boolean;
  liveByGroupId: Map<string, EnrichedSession[]>;
  creatureOf: (name: string) => string | undefined;
  onOpenChat: (threadId: string) => void;
  onOpenWoltChat: (wolt: string, focusChatId?: string) => void;
  onOpenSession?: (wolt: string, sessionName: string) => void;
}) {
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const toggle = (wolt: string) => setExpanded((prev) => ({ ...prev, [wolt]: !prev[wolt] }));

  return (
    <>
      {entries.map((entry) => {
        if (entry.kind === "group") {
          const c = entry.chat;
          const groupWorking = Boolean(c.group?.some((w) => (state.working_in?.[w] || []).includes(c.id)));
          const groupLive = !state.groups?.[c.id]?.closed && Boolean(liveByGroupId.get(c.id)?.length);
          const groupDot = groupWorking ? "working" : groupLive ? "awake" : "off";
          return (
            <GroupChatRow
              key={c.id}
              chat={c}
              title={state.names?.[c.id] || c.root.title || threadTitle(c.root)}
              liveState={groupDot}
              selected={c.id === current}
              compact={compact}
              tile={tile}
              creatureOf={creatureOf}
              onClick={() => onOpenChat(c.id)}
            />
          );
        }
        const g = entry.group;
        const selected = currentWolt === g.wolt;
        return (
          <UnifiedWoltRow
            key={`wolt:${g.wolt}`}
            group={g}
            state={state}
            ctx={ctx}
            selected={selected}
            expanded={Boolean(expanded[g.wolt])}
            compact={compact}
            tile={tile}
            creatureOf={creatureOf}
            onOpen={() => {
              if (g.topChat) onOpenWoltChat(g.wolt);
              else if (g.topUnlinked) onOpenSession?.(g.topUnlinked.session.wolt, g.topUnlinked.session.name);
            }}
            onToggleExpand={() => toggle(g.wolt)}
            onOpenSubChat={(chatId) => onOpenWoltChat(g.wolt, chatId)}
            onOpenSession={onOpenSession}
          />
        );
      })}
    </>
  );
}
