// Lodge-wide Chats | Sessions switcher: Telegram-style Chats tab (1:1s + groups by recency, search only)
// and a dedicated Sessions tab (all live + earlier agent processes, sort, desktop wolt filter, Message / Terminal / Stop / Resume).
import { ChevronDown, ChevronRight, PanelLeftClose, RotateCw, Search, SquarePen, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import type { Chat } from "./Home";
import { woltColor, woltFace, type Ctx } from "./Message";
import type { State } from "./room";
import { fetchSessions, resumeLodgeSession, type LodgeSession } from "./sessionsApi";
import { SessionInspectSheet } from "./SessionInspectSheet";
import { DirectChatRow, EarlierSessionRow, GroupChatRow, LiveSessionRow } from "./SessionRows";
import {
  buildSessionItems,
  explicitChatTitle,
  filterAndSortSessions,
  filterChats,
  groupSessionsByWolt,
  liveWoltCounts,
  type EnrichedSession,
  type ListTab,
  type SessionSort,
} from "./sessionsListModel";
import { threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";
import { Switch } from "./ui/Switch";
import { Tabs } from "./ui/Tabs";
import { Welcome, starterWolt } from "./Welcome";

const TAB_STORAGE_KEY = "lodge-list-tab";

const SORT_OPTIONS: Array<{ value: SessionSort; label: string }> = [
  { value: "recent", label: "Recent" },
  { value: "status", label: "Status" },
  { value: "wolt", label: "Wolt" },
];

function readSavedTab(fallback: ListTab): ListTab {
  try {
    const saved = localStorage.getItem(TAB_STORAGE_KEY);
    if (saved === "chats" || saved === "sessions") return saved;
  } catch {
    // ignore storage errors
  }
  return fallback;
}

export function SessionsList({
  state,
  ctx,
  chats,
  current,
  defaultTab,
  sessions: controlledLive,
  earlierSessions: controlledEarlier,
  onOpenChat,
  onAttachSession,
  onOpenTerminal,
  onStartWolt,
  onHello,
  helloCompact,
  onNew,
  onCollapse,
  fill,
  embedded,
  footer,
}: {
  state: State;
  ctx: Ctx;
  chats: Chat[];
  current?: string;
  defaultTab?: ListTab;
  sessions?: LodgeSession[]; // optional: pass directly in tests or previews; otherwise fetched from /api/sessions
  earlierSessions?: LodgeSession[];
  onOpenChat: (threadId: string) => void;
  onAttachSession?: (wolt: string, sessionName: string) => void;
  onOpenTerminal?: (session: LodgeSession) => void;
  onStartWolt?: (wolt: string) => void;
  onHello?: (wolt: string) => Promise<unknown>; // a new lodge: the empty chat list is the welcome card, with Say hi
  helloCompact?: boolean; // the welcome as one line: the list sits beside Home, which has the card
  onNew?: () => void;
  onCollapse?: () => void;
  fill?: boolean;
  embedded?: boolean; // phone home flow: matches Home.tsx sizing (48px faces, 15/14px text, full-bleed dividers)
  footer?: ReactNode;
}) {
  const [tab, setTabState] = useState<ListTab>(() => defaultTab ?? readSavedTab("chats"));
  const [live, setLive] = useState<LodgeSession[] | null>(controlledLive ?? null);
  const [earlier, setEarlier] = useState<LodgeSession[] | null>(controlledEarlier ?? null);
  const [err, setErr] = useState("");
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [showEarlier, setShowEarlier] = useState(false);
  const [query, setQuery] = useState("");
  const [wolt, setWolt] = useState("all");
  const [sort, setSort] = useState<SessionSort>("recent");
  const [inspecting, setInspecting] = useState<EnrichedSession | null>(null);
  const [resuming, setResuming] = useState("");
  const [actionErr, setActionErr] = useState("");

  const setTab = (next: ListTab) => {
    setTabState(next);
    if (defaultTab === undefined) {
      try {
        localStorage.setItem(TAB_STORAGE_KEY, next);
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
    if (rows) {
      setLive(rows);
      setErr("");
    } else {
      setErr("The lodge isn't answering.");
    }
  }, [controlledLive]);

  useEffect(() => {
    if (controlledLive !== undefined) return;
    void loadLive();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") void loadLive();
    }, 10_000);
    return () => window.clearInterval(timer);
  }, [controlledLive, loadLive]);

  const toggleEarlier = async () => {
    const next = !showEarlier;
    setShowEarlier(next);
    if (next && earlier === null && controlledEarlier === undefined) {
      setLoadingEarlier(true);
      const rows = await fetchSessions({ earlier: true });
      setEarlier(rows || []);
      setLoadingEarlier(false);
    }
  };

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

  const woltCounts = useMemo(() => liveWoltCounts(enrichedLive), [enrichedLive]);
  const activeWolt = embedded || wolt === "all" || !woltCounts.some((x) => x.wolt === wolt) ? "all" : wolt;

  const visibleChats = useMemo(
    () =>
      filterChats(chats, {
        query,
        chatTitle: (c) => explicitChatTitle(c, liveByChatId.get(c.id), state.names) || titleOf(c),
      }),
    [chats, query, liveByChatId, state.names, titleOf],
  );
  const visibleLive = useMemo(
    () => filterAndSortSessions(enrichedLive, { query, wolt: activeWolt, sort }),
    [enrichedLive, query, activeWolt, sort],
  );
  const visibleEarlier = useMemo(
    () => filterAndSortSessions(enrichedEarlier, { query, wolt: activeWolt, sort: "recent" }),
    [enrichedEarlier, query, activeWolt],
  );
  const strangers = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !onStartWolt) return [];
    const seenWolts = new Set(visibleChats.map((c) => c.wolt).filter(Boolean));
    return state.members.wolts.filter((w) => !w.paused && w.wolt.toLowerCase().includes(q) && !seenWolts.has(w.wolt));
  }, [query, onStartWolt, visibleChats, state.members.wolts]);

  const unreadChats = useMemo(() => chats.filter((c) => c.fresh).length, [chats]);
  const groupedLive = useMemo(() => groupSessionsByWolt(visibleLive), [visibleLive]);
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
    setInspecting(item);
  };

  const drawLiveRow = (item: EnrichedSession) => (
    <LiveSessionRow
      key={item.session.name}
      item={item}
      ctx={ctx}
      selected={item.chat?.id === current}
      compact={compact}
      creatureOf={creatureOf}
      onClick={() => openSession(item)}
    />
  );

  const secHead = (title: string, aside?: string) => (
    <div
      className={`${embedded ? "px-4 pt-3.5 pb-1.5" : "px-3 pt-3 pb-1"} flex items-baseline gap-2 font-mono font-semibold text-meta tracking-wider uppercase text-dim border-b border-line`}
    >
      <span className="flex-1">{title}</span>
      {aside && <span className="normal-case tracking-normal font-normal">{aside}</span>}
    </div>
  );

  const renderLiveRows = () => {
    if (err) return <p className="px-4 py-3 text-body text-acc">{err}</p>;
    if (live === null) return <p className="px-4 py-3 text-body text-dim">Loading…</p>;
    if (visibleLive.length === 0) return <p className="px-4 py-3 text-body text-dim">No live sessions.</p>;
    if (sort === "wolt") {
      return groupedLive.map((group) => (
        <div key={group.wolt}>
          <div
            className={`${embedded ? "px-4 pt-3 pb-1" : "px-3 pt-2.5 pb-1"} flex items-baseline gap-2 font-mono text-ui font-bold`}
          >
            <span style={{ color: woltColor(group.wolt, ctx.wolts) }}>{group.wolt}</span>
            <span className="text-small font-normal text-dim">{`${group.sessions.length} live`}</span>
          </div>
          {group.sessions.map(drawLiveRow)}
        </div>
      ));
    }
    return visibleLive.map(drawLiveRow);
  };

  const tabItems = [
    { key: "chats", label: "Chats", count: unreadChats > 0 ? unreadChats : undefined },
    { key: "sessions", label: "Sessions", count: live !== null && live.length > 0 ? live.length : undefined },
  ];

  const controls = (
    <div
      className={`flex-none ${embedded ? "px-4 pt-3 pb-2" : "px-3 pt-2.5 pb-2.5 border-b border-line"} flex flex-col gap-2.5`}
    >
      <div className="flex items-center gap-1.5">
        <Tabs
          label="Chats or sessions"
          at={tab}
          onPick={(k) => setTab(k === "sessions" ? "sessions" : "chats")}
          className="p-0.5 rounded-field bg-well border border-line"
          items={tabItems}
        />
        <span className="flex-1" />
        {tab === "sessions" && controlledLive === undefined && (
          <IconButton
            label="Refresh sessions"
            size="sm"
            tone="plain"
            icon={<RotateCw size={15} />}
            onClick={loadLive}
          />
        )}
        {!embedded && onNew && (
          <IconButton label="New chat" size="sm" tone="outline" icon={<SquarePen size={16} />} onClick={onNew} />
        )}
        {!embedded && onCollapse && (
          <IconButton
            label="Collapse the list"
            size="sm"
            tone="outline"
            icon={<PanelLeftClose size={16} />}
            onClick={onCollapse}
          />
        )}
      </div>

      <label
        className={`flex items-center gap-2 ${embedded ? "h-11 px-3 rounded-xl" : "h-9 px-2.5 rounded-field"} bg-panel border border-line focus-within:border-acc`}
      >
        <Search size={embedded ? 17 : 15} className="text-dim flex-none" />
        <input
          data-chat-search
          type="search"
          aria-label={tab === "chats" ? "Search chats" : "Filter sessions"}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={tab === "chats" ? "Search chats" : "Search sessions & wolts"}
          className={`flex-1 min-w-0 border-0 outline-0 bg-transparent ${embedded ? "text-lead" : "text-body"} text-ink`}
        />
        {query && (
          <IconButton
            press="none"
            label="Clear filter"
            size="sm"
            tone="plain"
            icon={<X size={embedded ? 16 : 14} />}
            onClick={() => setQuery("")}
          />
        )}
      </label>

      {tab === "sessions" && (
        <>
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-meta uppercase tracking-wider text-dim">Sort</span>
            <Switch label="Sort sessions" size="sm" value={sort} options={SORT_OPTIONS} onChange={setSort} />
          </div>

          {!embedded && woltCounts.length > 1 && (
            <section aria-label="Filter by wolt" className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
              <Pill on={activeWolt === "all"} onClick={() => setWolt("all")}>
                All
              </Pill>
              {woltCounts.map(({ wolt: name, count }) => (
                <Pill
                  key={name}
                  on={activeWolt === name}
                  onClick={() => setWolt(name)}
                  icon={<Face src={woltFace(name, creatureOf(name))} size="xs" />}
                >
                  {`${name} · ${count}`}
                </Pill>
              ))}
            </section>
          )}
        </>
      )}
    </div>
  );

  const greet = !query.trim() && !chats.length && onHello ? starterWolt(state) : undefined; // a new lodge
  const chatsBody = (
    <>
      {visibleChats.length === 0 ? (
        greet && onHello ? (
          <div className="p-3">
            <Welcome compact={helloCompact} wolt={greet} state={state} onHello={onHello} />
          </div>
        ) : (
          <p className="px-4 py-6 text-center text-body text-dim">
            {query.trim() ? "No matching chats." : "No chats yet."}
          </p>
        )
      ) : (
        <section>
          {visibleChats.map((c) =>
            c.group ? (
              <GroupChatRow
                key={c.id}
                chat={c}
                title={titleOf(c)}
                selected={c.id === current}
                compact={compact}
                creatureOf={creatureOf}
                onClick={() => onOpenChat(c.id)}
              />
            ) : (
              <DirectChatRow
                key={c.id}
                chat={c}
                live={liveByChatId.get(c.id)}
                title={explicitChatTitle(c, liveByChatId.get(c.id), state.names)}
                ctx={ctx}
                selected={c.id === current}
                compact={compact}
                creatureOf={creatureOf}
                onClick={() => onOpenChat(c.id)}
              />
            ),
          )}
        </section>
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
    </>
  );

  const sessionsBody = (
    <>
      <section>
        {secHead(`Live · ${visibleLive.length}`)}
        {renderLiveRows()}
      </section>

      <div className="mt-1">
        <Press
          press="none"
          onClick={toggleEarlier}
          aria-expanded={showEarlier}
          className={`w-full flex items-center gap-1.5 ${embedded ? "px-4 py-3" : "px-3 py-2.5"} border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui font-semibold cursor-pointer text-left`}
        >
          {showEarlier ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          <span>{`Earlier sessions${earlier !== null ? ` · ${visibleEarlier.length}` : ""}`}</span>
        </Press>

        {showEarlier && (
          <div>
            {actionErr && <p className="px-4 py-2 m-0 text-small text-acc">{actionErr}</p>}
            {loadingEarlier ? (
              <p className="px-4 py-3 m-0 text-body text-dim">Loading earlier sessions…</p>
            ) : visibleEarlier.length === 0 ? (
              <p className="px-4 py-3 m-0 text-body text-dim">No earlier sessions.</p>
            ) : (
              visibleEarlier.map((item) => (
                <EarlierSessionRow
                  key={item.session.name}
                  item={item}
                  ctx={ctx}
                  resuming={resuming === item.session.name}
                  compact={compact}
                  creatureOf={creatureOf}
                  onResume={() => void handleResume(item)}
                />
              ))
            )}
          </div>
        )}
      </div>
    </>
  );

  const body = (
    <div className={embedded ? "pb-6" : "flex-1 min-h-0 overflow-y-auto overscroll-contain pb-4"}>
      {tab === "chats" ? chatsBody : sessionsBody}
      {footer}
    </div>
  );

  const sheet = inspecting && (
    <SessionInspectSheet
      item={inspecting}
      ctx={ctx}
      terminalHere={state.terminal_here}
      onClose={() => setInspecting(null)}
      onAttach={onAttachSession}
      onOpenTerminal={onOpenTerminal}
      onStopped={(stopped) => {
        setLive((prev) => (prev ? prev.filter((s) => s.name !== stopped.name) : prev));
        setEarlier((prev) => (prev ? [stopped, ...prev.filter((s) => s.name !== stopped.name)] : prev));
      }}
    />
  );

  if (embedded) {
    return (
      <div className="bg-home">
        {controls}
        {body}
        {sheet}
      </div>
    );
  }

  return (
    <aside
      aria-label={tab === "chats" ? "Chats" : "Sessions"}
      className={`${fill ? "flex-1 min-w-0" : "flex-none w-80"} h-full flex flex-col border-r border-line bg-sidebar`}
    >
      {controls}
      {body}
      {sheet}
    </aside>
  );
}
