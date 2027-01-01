// Top search + For you / All audience bar for SessionsList, shared across phone home and desktop sidebar.
import { PanelLeftClose, Search, SquarePen, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { GentleButton } from "./GentleButton";
import { LIST_AUDIENCE_EVENT, readListAudience, writeListAudience, type ListAudience } from "./sessionsListModel";
import { IconButton } from "./ui/Button";
import { Switch, type SwitchOption } from "./ui/Switch";

const AUDIENCE_OPTIONS: SwitchOption<ListAudience>[] = [
  { value: "human", label: "For you" },
  { value: "all", label: "All" },
];

export function useListAudience(): [ListAudience, (next: ListAudience) => void] {
  const [audience, setAudienceState] = useState<ListAudience>(readListAudience);

  useEffect(() => {
    const sync = (e: Event) => {
      const detail = (e as CustomEvent<ListAudience | undefined>).detail;
      if (detail === "human" || detail === "all") setAudienceState(detail);
    };
    window.addEventListener(LIST_AUDIENCE_EVENT, sync);
    return () => window.removeEventListener(LIST_AUDIENCE_EVENT, sync);
  }, []);

  const setAudience = useCallback((next: ListAudience) => {
    setAudienceState(next);
    writeListAudience(next);
  }, []);

  return [audience, setAudience];
}

export function SessionsListHeader({
  query,
  onQueryChange,
  audience,
  onAudienceChange,
  hiddenActiveCount,
  embedded,
  noSearch,
  onSearch,
  onNew,
  onCollapse,
}: {
  query: string;
  onQueryChange: (next: string) => void;
  audience: ListAudience;
  onAudienceChange: (next: ListAudience) => void;
  hiddenActiveCount: number;
  embedded?: boolean;
  noSearch?: boolean;
  onSearch?: () => void;
  onNew?: () => void;
  onCollapse?: () => void;
}) {
  const slim = (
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
  );

  const fullControls = (
    <div
      className={`flex-none ${embedded ? "px-4 pt-3 pb-1.5" : "px-3 py-2 border-b border-line"} flex flex-col gap-2`}
    >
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
            onChange={(e) => onQueryChange(e.target.value)}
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
              onClick={() => onQueryChange("")}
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
      {noSearch ? slim : fullControls}
      <div
        className={`flex-none flex items-center justify-between gap-2 ${embedded ? "px-4 pb-2" : "px-3 py-1.5"} border-b border-line`}
      >
        <Switch
          label="Show conversations"
          size="sm"
          value={audience}
          options={AUDIENCE_OPTIONS}
          onChange={onAudienceChange}
        />
        {!query.trim() && audience === "human" && hiddenActiveCount > 0 && (
          <span className="font-mono text-label text-dim">{hiddenActiveCount} background</span>
        )}
      </div>
    </>
  );
}
