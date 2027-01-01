// Unified single-scroll Lodge list: Active (running sessions & active groups) then Recent (stopped chats & groups),
// with one For you / All audience switch, Search and New chat. What is over is in Recent, once.
import { ChevronDown, ChevronRight, Search } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import type { Chat } from "./Home";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import type { State } from "./room";
import { fetchSessions, resumeLodgeSession, type LodgeSession } from "./sessionsApi";
import { DirectChatRow, EarlierSessionRow, GroupChatRow, LiveSessionRow } from "./SessionRows";
import { SessionsListHeader, useListAudience } from "./SessionsListHeader";
import {
  buildSessionItems,
  chatLifecycle,
  explicitChatTitle,
  filterAndSortSessions,
  filterByAudience,
  filterChats,
  liveGroupsFromSessions,
  sliceVisibleEarlier,
  splitActiveAndRecent,
  type EnrichedSession,
} from "./sessionsListModel";
import { threadTitle } from "./Threads";
import { IconButton, LinkButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { Press } from "./ui/Press";
import { Welcome, starterWolt } from "./Welcome";

const RECENT_OPEN_KEY = "lodge-list-recent-open"; // Recent starts folded; unfolding it is remembered on this device

function readRecentOpen(): boolean {
  try {
    return localStorage.getItem(RECENT_OPEN_KEY) === "1";
  } catch {
    return false;
  }
}

const LOOSE_SHOWN = 3;

export function SessionsList({
  state,
  ctx,
  chats,
  current,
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
  const [live, setLive] = useState<LodgeSession[] | null>(controlledLive ?? null);
  const [earlier, setEarlier] = useState<LodgeSession[] | null>(controlledEarlier ?? null);
  const [allLoose, setAllLoose] = useState(false); // sessions that never had a chat: a few, and the rest on a tap
  const [showRecent, setShowRecent] = useState(readRecentOpen); // the list opens on what is running; Recent unfolds on a tap
  const [query, setQuery] = useState("");
  const [audience, setAudience] = useListAudience();
  const [resuming, setResuming] = useState("");
  const [actionErr, setActionErr] = useState("");

  const foldRecent = (open: boolean) => {
    setShowRecent(open);
    try {
      localStorage.setItem(RECENT_OPEN_KEY, open ? "1" : "0");
    } catch {
      // not remembered: it still holds until the page is closed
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
    if (earlier !== null || controlledEarlier !== undefined) return;
    let gone = false;
    void fetchSessions({ earlier: true }).then((rows) => {
      if (!gone) setEarlier(rows || []);
    });
    return () => {
      gone = true;
    };
  }, [earlier, controlledEarlier]);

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

  const allVisibleChats = useMemo(
    () =>
      filterChats(chats, {
        query,
        chatTitle: (c) => explicitChatTitle(c, liveByChatId.get(c.id), state.names, state.session_info) || titleOf(c),
      }),
    [chats, query, liveByChatId, state.names, state.session_info, titleOf],
  );
  const allUnlinkedLive = useMemo(
    () =>
      filterAndSortSessions(
        enrichedLive.filter((x) => x.shadow),
        { query, wolt: "all", sort: "recent" },
      ),
    [enrichedLive, query],
  );
  const allVisibleEarlier = useMemo(
    () =>
      filterAndSortSessions(
        enrichedEarlier.filter((x) => !x.chat && x.groupIds.length === 0), // one with a chat is already a row: its chat
        { query, wolt: "all", sort: "recent" },
      ),
    [enrichedEarlier, query],
  );
  const { visibleChats, unlinkedLive, visibleEarlier, hiddenActiveCount, hiddenRecentCount } = useMemo(
    () =>
      filterByAudience({
        audience,
        query,
        current,
        visibleChats: allVisibleChats,
        unlinkedLive: allUnlinkedLive,
        visibleEarlier: allVisibleEarlier,
        liveByChatId,
        liveByGroupId,
        state,
      }),
    [audience, query, current, allVisibleChats, allUnlinkedLive, allVisibleEarlier, liveByChatId, liveByGroupId, state],
  );
  const { active, recent } = useMemo(
    () => splitActiveAndRecent(visibleChats, unlinkedLive, liveByChatId, state, liveByGroupId),
    [visibleChats, unlinkedLive, liveByChatId, state, liveByGroupId],
  );
  const strangers = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !onStartWolt) return [];
    const seenWolts = new Set<string>();
    for (const entry of active) {
      if (entry.kind === "chat" && entry.chat.wolt) seenWolts.add(entry.chat.wolt);
      if (entry.kind === "session") seenWolts.add(entry.item.session.wolt);
    }
    for (const c of recent) if (c.wolt) seenWolts.add(c.wolt);
    return state.members.wolts.filter((w) => !w.paused && w.wolt.toLowerCase().includes(q) && !seenWolts.has(w.wolt));
  }, [query, onStartWolt, active, recent, state.members.wolts]);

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

  const controls = (
    <SessionsListHeader
      query={query}
      onQueryChange={setQuery}
      audience={audience}
      onAudienceChange={setAudience}
      hiddenActiveCount={hiddenActiveCount}
      embedded={embedded}
      noSearch={noSearch}
      onSearch={onSearch}
      onNew={onNew}
      onCollapse={onCollapse}
    />
  );
  const hasHiddenBackground = !query.trim() && audience === "human" && (hiddenActiveCount > 0 || hiddenRecentCount > 0);
  const greet =
    !query.trim() && !hasHiddenBackground && !chats.length && !active.length && onHello
      ? starterWolt(state)
      : undefined;
  const older = recent.length + visibleEarlier.length;
  const { shown: shownEarlier, moreCount: moreEarlier } = sliceVisibleEarlier(
    visibleEarlier,
    allLoose || query.trim() !== "",
    LOOSE_SHOWN,
  );
  const nothingShown = active.length === 0 && older === 0;

  const body = (
    <div className={embedded ? "pb-6" : "flex-1 min-h-0 overflow-y-auto overscroll-contain pb-4"}>
      {nothingShown ? (
        greet && onHello ? (
          <div className="p-3">
            <Welcome compact={helloCompact} wolt={greet} state={state} onHello={onHello} />
          </div>
        ) : hasHiddenBackground ? (
          <div className="px-4 py-6 text-center text-body text-dim flex flex-col items-center gap-2">
            <p className="m-0">
              {hiddenActiveCount > 0
                ? `No chats for you right now · ${hiddenActiveCount} running in background.`
                : "No chats for you yet · background sessions are in All."}
            </p>
            <LinkButton tone="warm" onClick={() => setAudience("all")}>
              Show all sessions
            </LinkButton>
          </div>
        ) : (
          <p className="px-4 py-6 text-center text-body text-dim">
            {query.trim() ? "No matching chats." : "No chats yet."}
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

          {older > 0 && (
            <section aria-label="Recent">
              {
                <Press
                  press="none"
                  onClick={() => foldRecent(!showRecent)}
                  aria-expanded={showRecent || !!query.trim()}
                  className={`w-full flex items-center gap-1.5 ${embedded ? "px-4 py-3 text-ui" : "px-3 py-2 text-meta tracking-wider uppercase"} border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono font-semibold cursor-pointer text-left`}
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
              }
              {(showRecent || !!query.trim()) && (
                <>
                  {recent.map((c) => renderChat(c, liveByChatId.get(c.id)))}
                  {actionErr && <p className="px-4 py-2 m-0 text-small text-acc">{actionErr}</p>}
                  {shownEarlier.map((item) => (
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
                  {moreEarlier > 0 && (
                    <Press
                      press="none"
                      onClick={() => setAllLoose(true)}
                      className="w-full px-4 py-2.5 border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui cursor-pointer text-left"
                    >
                      {moreEarlier} more without a chat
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
                style={{ color: voiceInk(woltColor(w.wolt, ctx.wolts)) }}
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
