// Unified single-scroll Lodge list: Active (all running sessions & active groups) then Recent (stopped chats & groups),
// with one "Live only" toggle, Search and New chat. What is over is in Recent, once. Zero tabs, zero counts, zero Background split.
import { Activity, ChevronDown, ChevronRight, PanelLeftClose, Search, SquarePen, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import type { Chat } from "./Home";
import { woltColor, woltFace, type Ctx } from "./Message";
import type { State } from "./room";
import { fetchSessions, resumeLodgeSession, type LodgeSession } from "./sessionsApi";
import { DirectChatRow, EarlierSessionRow, GroupChatRow, LiveSessionRow } from "./SessionRows";
import {
  buildSessionItems,
  chatLifecycle,
  explicitChatTitle,
  filterAndSortSessions,
  filterChats,
  liveGroupsFromSessions,
  splitActiveAndRecent,
  type EnrichedSession,
} from "./sessionsListModel";
import { threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { GentleButton } from "./GentleButton";
import { Face } from "./ui/Face";
import { Press } from "./ui/Press";
import { Welcome, starterWolt } from "./Welcome";

const LIVE_ONLY_KEY = "lodge-list-live-only";

function readLiveOnly(fallback: boolean): boolean {
  try {
    return localStorage.getItem(LIVE_ONLY_KEY) === "1";
  } catch {
    return fallback;
  }
}

const LOOSE_SHOWN = 3;

export function SessionsList({
  state,
  ctx,
  chats,
  current,
  defaultLiveOnly,
  sessions: controlledLive,
  earlierSessions: controlledEarlier,
  onOpenChat,
  onOpenSession,
  onStartWolt,
  onHello,
  helloCompact,
  onNew,
  onSearch,
  onCollapse,
  fill,
  embedded,
  noSearch,
  tiles,
  footer,
}: {
  state: State;
  ctx: Ctx;
  chats: Chat[];
  current?: string;
  defaultLiveOnly?: boolean;
  sessions?: LodgeSession[]; // optional: pass directly in tests or previews; otherwise fetched from /api/sessions
  earlierSessions?: LodgeSession[];
  onOpenChat: (threadId: string) => void;
  onOpenSession?: (wolt: string, sessionName: string) => void;
  onStartWolt?: (wolt: string) => void;
  onHello?: (wolt: string) => Promise<unknown>;
  helloCompact?: boolean;
  onNew?: () => void;
  onSearch?: () => void; // with noSearch: opens the lodge's menu (⌘K), which finds chats and everything else
  onCollapse?: () => void;
  fill?: boolean;
  embedded?: boolean;
  noSearch?: boolean; // finding things is the menu's job (⌘K): the list keeps one slim line of its own
  tiles?: boolean; // in the lodge's bar: narrow, the chats are a column of faces; the list itself comes with the open bar
  footer?: ReactNode;
}) {
  const [liveOnly, setLiveOnlyState] = useState<boolean>(() => defaultLiveOnly ?? readLiveOnly(false));
  const [live, setLive] = useState<LodgeSession[] | null>(controlledLive ?? null);
  const [earlier, setEarlier] = useState<LodgeSession[] | null>(controlledEarlier ?? null);
  const [allLoose, setAllLoose] = useState(false); // sessions that never had a chat: a few, and the rest on a tap
  const [showRecent, setShowRecent] = useState(!embedded); // on a phone the list opens on what is running; Recent unfolds on a tap
  const [query, setQuery] = useState("");
  const [resuming, setResuming] = useState("");
  const [actionErr, setActionErr] = useState("");

  const setLiveOnly = (next: boolean) => {
    setLiveOnlyState(next);
    if (defaultLiveOnly === undefined) {
      try {
        localStorage.setItem(LIVE_ONLY_KEY, next ? "1" : "0");
      } catch {
        // ignore storage errors
      }
    }
  };

  useEffect(() => {
    if (controlledLive !== undefined) setLive(controlledLive);
  }, [controlledLive]);

  useEffect(() => {
    if (controlledEarlier !== undefined) setEarlier(controlledEarlier);
  }, [controlledEarlier]);

  const loadLive = useCallback(async () => {
    if (controlledLive !== undefined) return;
    const rows = await fetchSessions();
    if (rows) setLive(rows);
  }, [controlledLive]);

  useEffect(() => {
    if (controlledLive !== undefined) return;
    void loadLive();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadLive();
    }, 10_000);
    return () => window.clearInterval(timer);
  }, [controlledLive, loadLive]);

  // Sessions that are over and never had a chat (started in a terminal, by a schedule) sit at the foot of Recent.
  // They are asked for once, when Recent can be seen.
  useEffect(() => {
    if (liveOnly || earlier !== null || controlledEarlier !== undefined) return;
    let gone = false;
    void fetchSessions({ earlier: true }).then((rows) => {
      if (!gone) setEarlier(rows || []);
    });
    return () => {
      gone = true;
    };
  }, [liveOnly, earlier, controlledEarlier]);

  const titleOf = useCallback((chat: Chat) => threadTitle(chat.root), []);
  const explicitNameOf = useCallback((chat: Chat) => state.names?.[chat.id] || chat.root.title || "", [state.names]);
  const creatureOf = useCallback((name: string) => ctx.wolts.find((w) => w.wolt === name)?.creature, [ctx.wolts]);

  const enrichedLive = useMemo(
    () => buildSessionItems(live || [], chats, state, { chatTitle: explicitNameOf }),
    [live, chats, state, explicitNameOf],
  );
  const enrichedEarlier = useMemo(
    () => buildSessionItems(earlier || [], chats, state, { earlier: true, chatTitle: explicitNameOf }),
    [earlier, chats, state, explicitNameOf],
  );
  const liveByChatId = useMemo(() => {
    const map = new Map<string, EnrichedSession>();
    for (const item of enrichedLive) {
      if (item.chat && !map.has(item.chat.id)) map.set(item.chat.id, item);
    }
    return map;
  }, [enrichedLive]);
  const liveByGroupId = useMemo(() => liveGroupsFromSessions(enrichedLive), [enrichedLive]);

  const visibleChats = useMemo(
    () =>
      filterChats(chats, {
        query,
        chatTitle: (c) => explicitChatTitle(c, liveByChatId.get(c.id), state.names, state.session_info) || titleOf(c),
      }),
    [chats, query, liveByChatId, state.names, state.session_info, titleOf],
  );
  const unlinkedLive = useMemo(
    () =>
      filterAndSortSessions(
        enrichedLive.filter((x) => x.shadow),
        { query, wolt: "all", sort: "recent" },
      ),
    [enrichedLive, query],
  );
  const { active, recent } = useMemo(
    () => splitActiveAndRecent(visibleChats, unlinkedLive, liveByChatId, state, liveByGroupId),
    [visibleChats, unlinkedLive, liveByChatId, state, liveByGroupId],
  );
  const visibleEarlier = useMemo(
    () =>
      filterAndSortSessions(
        enrichedEarlier.filter((x) => !x.chat && x.groupIds.length === 0), // one with a chat is already a row: its chat
        { query, wolt: "all", sort: "recent" },
      ),
    [enrichedEarlier, query],
  );
  const strangers = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !onStartWolt) return [];
    const seenWolts = new Set<string>();
    for (const entry of active) {
      if (entry.kind === "chat" && entry.chat.wolt) seenWolts.add(entry.chat.wolt);
      if (entry.kind === "session") seenWolts.add(entry.item.session.wolt);
    }
    if (!liveOnly) {
      for (const c of recent) if (c.wolt) seenWolts.add(c.wolt);
    }
    return state.members.wolts.filter((w) => !w.paused && w.wolt.toLowerCase().includes(q) && !seenWolts.has(w.wolt));
  }, [query, onStartWolt, active, recent, liveOnly, state.members.wolts]);

  const compact = !embedded;

  const handleResume = async (item: EnrichedSession) => {
    setResuming(item.session.name);
    setActionErr("");
    const fail = await resumeLodgeSession(item.session.wolt, item.session.name);
    setResuming("");
    if (fail) {
      setActionErr(fail);
      return;
    }
    const resumed: LodgeSession = { ...item.session, at: Math.floor(Date.now() / 1000) };
    setEarlier((prev) => (prev ? prev.filter((s) => s.name !== item.session.name) : prev));
    setLive((prev) => [resumed, ...(prev || []).filter((s) => s.name !== item.session.name)]);
  };

  const openSession = (item: EnrichedSession) => {
    if (item.chat) {
      onOpenChat(item.chat.id);
      return;
    }
    onOpenSession?.(item.session.wolt, item.session.name);
  };

  const secHead = (title: string) => (
    <div
      className={`${embedded ? "px-4 pt-3.5 pb-1.5" : "px-3 pt-3 pb-1"} font-mono font-semibold text-meta tracking-wider uppercase text-dim border-b border-line`}
    >
      {title}
    </div>
  );

  const renderChat = (c: Chat, liveItem?: EnrichedSession, tile?: boolean) => {
    if (c.group) {
      const groupWorking = c.group.some((w) => (state.working_in?.[w] || []).includes(c.id));
      const groupLive = !state.groups?.[c.id]?.closed && Boolean(liveByGroupId.get(c.id)?.length);
      const groupDot = groupWorking ? "working" : groupLive ? "awake" : "off";
      return (
        <GroupChatRow
          key={c.id}
          chat={c}
          title={state.names?.[c.id] || c.root.title || titleOf(c)}
          liveState={groupDot}
          selected={c.id === current}
          compact={compact}
          tile={tile}
          creatureOf={creatureOf}
          onClick={() => onOpenChat(c.id)}
        />
      );
    }
    return (
      <DirectChatRow
        key={c.id}
        chat={c}
        live={liveItem}
        lifecycle={chatLifecycle(c, liveItem, state)}
        title={explicitChatTitle(c, liveItem, state.names, state.session_info)}
        ctx={ctx}
        selected={c.id === current}
        compact={compact}
        tile={tile}
        creatureOf={creatureOf}
        onClick={() => onOpenChat(c.id)}
      />
    );
  };

  const liveToggle = (
    <IconButton
      press="none"
      label={liveOnly ? "Live only: showing running chats. Show all" : "Live only: show running chats"}
      size="sm"
      tone={liveOnly ? "accent" : "plain"}
      icon={<Activity size={15} aria-hidden />}
      onClick={() => setLiveOnly(!liveOnly)}
    />
  );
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
        <span className="flex-1 font-mono font-semibold text-meta tracking-wider uppercase text-dim">
          {liveOnly ? "Running" : "Chats"}
        </span>
      )}
      {liveToggle}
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
            onChange={(e) => setQuery(e.target.value)}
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
              onClick={() => setQuery("")}
            />
          )}
        </label>
        {liveToggle}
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

  const controls = noSearch ? slim : fullControls;
  const greet = !query.trim() && !chats.length && !active.length && onHello ? starterWolt(state) : undefined;
  const older = recent.length + visibleEarlier.length;
  const nothingShown = active.length === 0 && (liveOnly || older === 0);

  const body = (
    <div className={embedded ? "pb-6" : "flex-1 min-h-0 overflow-y-auto overscroll-contain pb-4"}>
      {nothingShown ? (
        greet && onHello ? (
          <div className="p-3">
            <Welcome compact={helloCompact} wolt={greet} state={state} onHello={onHello} />
          </div>
        ) : (
          <p className="px-4 py-6 text-center text-body text-dim">
            {query.trim() ? "No matching chats." : liveOnly ? "No active sessions." : "No chats yet."}
          </p>
        )
      ) : (
        <>
          {active.length > 0 && (
            <section aria-label="Active">
              {secHead("Active")}
              {active.map((entry) =>
                entry.kind === "chat" ? (
                  renderChat(entry.chat, entry.live)
                ) : (
                  <LiveSessionRow
                    key={entry.item.session.name}
                    item={entry.item}
                    ctx={ctx}
                    selected={entry.item.chat?.id === current}
                    compact={compact}
                    creatureOf={creatureOf}
                    onClick={() => openSession(entry.item)}
                  />
                ),
              )}
            </section>
          )}

          {!liveOnly && older > 0 && (
            <section aria-label="Recent">
              {embedded ? (
                <Press
                  press="none"
                  onClick={() => setShowRecent(!showRecent)}
                  aria-expanded={showRecent || !!query.trim()}
                  className="w-full flex items-center gap-1.5 px-4 py-3 border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui font-semibold cursor-pointer text-left"
                >
                  {showRecent || query.trim() ? (
                    <ChevronDown size={16} aria-hidden />
                  ) : (
                    <ChevronRight size={16} aria-hidden />
                  )}
                  <span>Recent</span>
                  <span className="font-normal">{older}</span>
                  {recent.some((c) => c.fresh) && (
                    <>
                      <span className="ml-auto flex-none w-2.5 h-2.5 rounded-full bg-acc" aria-hidden />
                      <span className="sr-only">new messages</span>
                    </>
                  )}
                </Press>
              ) : (
                secHead("Recent")
              )}
              {(showRecent || !!query.trim()) && (
                <>
                  {recent.map((c) => renderChat(c, liveByChatId.get(c.id)))}
                  {actionErr && <p className="px-4 py-2 m-0 text-small text-acc">{actionErr}</p>}
                  {(allLoose || query.trim() ? visibleEarlier : visibleEarlier.slice(0, LOOSE_SHOWN)).map((item) => (
                    <EarlierSessionRow
                      key={item.session.name}
                      item={item}
                      ctx={ctx}
                      resuming={resuming === item.session.name}
                      compact={compact}
                      creatureOf={creatureOf}
                      onOpen={() => openSession(item)}
                      onResume={() => void handleResume(item)}
                    />
                  ))}
                  {!allLoose && !query.trim() && visibleEarlier.length > LOOSE_SHOWN && (
                    <Press
                      press="none"
                      onClick={() => setAllLoose(true)}
                      className="w-full px-4 py-2.5 border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui cursor-pointer text-left"
                    >
                      {visibleEarlier.length - LOOSE_SHOWN} more without a chat
                    </Press>
                  )}
                </>
              )}
            </section>
          )}
        </>
      )}

      {strangers.length > 0 && onStartWolt && (
        <section>
          {secHead("Start a chat")}
          {strangers.map((w) => (
            <Press
              key={w.wolt}
              press="none"
              onClick={() => {
                setQuery("");
                onStartWolt(w.wolt);
              }}
              className={`w-full flex items-center ${embedded ? "px-4 py-3 gap-3" : "px-3 py-2.5 gap-2.5"} border-0 border-b border-line bg-transparent hover:bg-wash text-left cursor-pointer`}
            >
              <Face src={woltFace(w.wolt, w.creature)} size={embedded ? "md" : "sm"} />
              <b
                className={`font-mono font-bold ${embedded ? "text-reading" : "text-body"}`}
                style={{ color: woltColor(w.wolt, ctx.wolts) }}
              >
                {w.wolt}
              </b>
              <span className="ml-auto font-mono text-small text-dim">start</span>
            </Press>
          ))}
        </section>
      )}

      {footer}
    </div>
  );

  if (embedded) {
    return (
      <div className="bg-home">
        {controls}
        {body}
      </div>
    );
  }

  return (
    <aside
      aria-label="Chats"
      className={`relative ${fill ? "flex-1 min-w-0" : "flex-none w-80"} h-full flex flex-col border-r border-line bg-sidebar`}
    >
      {tiles ? (
        <>
          <div className="rail-wide flex-1 min-h-0 flex flex-col">
            {controls}
            {body}
          </div>
          <div
            data-chat-tiles
            className="rail-narrow absolute inset-y-0 left-0 w-15 flex flex-col items-center gap-1 pt-1 pb-2 overflow-hidden"
          >
            {onSearch && (
              <IconButton
                press="none"
                label="Search chats, wolts and commands (⌘K)"
                tone="plain"
                icon={<Search size={17} aria-hidden />}
                onClick={onSearch}
              />
            )}
            {active.map((entry) =>
              entry.kind === "chat" ? (
                renderChat(entry.chat, entry.live, true)
              ) : (
                <LiveSessionRow
                  key={entry.item.session.name}
                  item={entry.item}
                  ctx={ctx}
                  selected={entry.item.chat?.id === current}
                  tile
                  creatureOf={creatureOf}
                  onClick={() => openSession(entry.item)}
                />
              ),
            )}
          </div>
        </>
      ) : (
        <>
          {controls}
          {body}
        </>
      )}
    </aside>
  );
}
