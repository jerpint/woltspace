// Lodge-wide active sessions list: Telegram-style readability (matching Home.tsx on phone, compact on desktop),
// showing active sessions across the lodge (linked phone chats + background sessions), Search + Sort + Wolt pills,
// collapsible Earlier fold with one-tap Resume, and modular `groupsMode` ("split" | "unified").
import { ChevronDown, ChevronRight, PanelLeftClose, RotateCw, Search, SquarePen, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import type { Chat } from "./Home";
import { woltColor, woltFace, type Ctx } from "./Message";
import { fetchSessions, resumeLodgeSession, type LodgeSession, type State } from "./room";
import { SessionInspectSheet } from "./SessionInspectSheet";
import { DirectChatRow, EarlierSessionRow, GroupChatRow, LiveSessionRow } from "./SessionRows";
import {
  buildSessionItems,
  filterAndSortSessions,
  filterGroups,
  groupSessionsByWolt,
  liveWoltCounts,
  mergeGroupsAndSessions,
  unlinkedDirectChats,
  type EnrichedSession,
  type GroupsMode,
  type SessionSort,
} from "./sessionsListModel";
import { threadTitle } from "./Threads";
import { IconButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { Chip } from "./ui/parts";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";
import { Switch } from "./ui/Switch";

const SORT_OPTIONS: Array<{ value: SessionSort; label: string }> = [
  { value: "recent", label: "Recent" },
  { value: "status", label: "Status" },
  { value: "wolt", label: "Wolt" },
];

export function SessionsList({
  state,
  ctx,
  chats,
  current,
  groupsMode = "unified",
  sessions: controlledLive,
  earlierSessions: controlledEarlier,
  onOpenChat,
  onAttachSession,
  onOpenTerminal,
  onStartWolt,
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
  groupsMode?: GroupsMode; // "split" = Groups section above Live sessions; "unified" = single sorted feed
  sessions?: LodgeSession[]; // optional: pass directly in tests or previews; otherwise fetched from /api/sessions
  earlierSessions?: LodgeSession[];
  onOpenChat: (threadId: string) => void;
  onAttachSession?: (wolt: string, sessionName: string) => void;
  onOpenTerminal?: (session: LodgeSession) => void;
  onStartWolt?: (wolt: string) => void;
  onNew?: () => void;
  onCollapse?: () => void;
  fill?: boolean;
  embedded?: boolean; // phone home flow: matches Home.tsx sizing (48px faces, 15/14px text, full-bleed dividers)
  footer?: ReactNode;
}) {
  const [live, setLive] = useState<LodgeSession[] | null>(controlledLive ?? null);
  const [earlier, setEarlier] = useState<LodgeSession[] | null>(controlledEarlier ?? null);
  const [err, setErr] = useState("");
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [showEarlier, setShowEarlier] = useState(false);
  const [showOtherChats, setShowOtherChats] = useState(false);
  const [query, setQuery] = useState("");
  const [wolt, setWolt] = useState("all");
  const [sort, setSort] = useState<SessionSort>("recent");
  const [inspecting, setInspecting] = useState<EnrichedSession | null>(null);
  const [resuming, setResuming] = useState("");
  const [actionErr, setActionErr] = useState("");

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
  const creatureOf = useCallback((name: string) => ctx.wolts.find((w) => w.wolt === name)?.creature, [ctx.wolts]);

  const enrichedLive = useMemo(
    () => buildSessionItems(live || [], chats, state, { chatTitle: titleOf }),
    [live, chats, state, titleOf],
  );
  const enrichedEarlier = useMemo(
    () => buildSessionItems(earlier || [], chats, state, { earlier: true, chatTitle: titleOf }),
    [earlier, chats, state, titleOf],
  );

  const woltCounts = useMemo(() => liveWoltCounts(enrichedLive), [enrichedLive]);
  const activeWolt = wolt === "all" || woltCounts.some((x) => x.wolt === wolt) ? wolt : "all";

  const visibleGroups = useMemo(
    () => filterGroups(chats, { query, wolt: activeWolt, groupTitle: titleOf }),
    [chats, query, activeWolt, titleOf],
  );
  const visibleLive = useMemo(
    () => filterAndSortSessions(enrichedLive, { query, wolt: activeWolt, sort }),
    [enrichedLive, query, activeWolt, sort],
  );
  const visibleEarlier = useMemo(
    () => filterAndSortSessions(enrichedEarlier, { query, wolt: activeWolt, sort: "recent" }),
    [enrichedEarlier, query, activeWolt],
  );
  const otherChats = useMemo(
    () => unlinkedDirectChats(chats, enrichedLive, { query, wolt: activeWolt, chatTitle: titleOf }),
    [chats, enrichedLive, query, activeWolt, titleOf],
  );
  const strangers = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || !onStartWolt) return [];
    const seenWolts = new Set([...visibleLive.map((x) => x.session.wolt), ...otherChats.map((c) => c.wolt)]);
    return state.members.wolts.filter((w) => !w.paused && w.wolt.toLowerCase().includes(q) && !seenWolts.has(w.wolt));
  }, [query, onStartWolt, visibleLive, otherChats, state.members.wolts]);

  const shadowCount = useMemo(() => enrichedLive.filter((item) => item.shadow).length, [enrichedLive]);
  const groupedLive = useMemo(() => groupSessionsByWolt(visibleLive), [visibleLive]);
  const unifiedFeed = useMemo(
    () => mergeGroupsAndSessions(visibleGroups, visibleLive, sort),
    [visibleGroups, visibleLive, sort],
  );
  const noLiveSessions = !live?.length;
  const expandOther = showOtherChats || noLiveSessions || query.trim().length > 0;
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

  const drawGroupRow = (g: Chat) => (
    <GroupChatRow
      key={g.id}
      chat={g}
      title={titleOf(g)}
      selected={g.id === current}
      groupsMode={groupsMode}
      compact={compact}
      creatureOf={creatureOf}
      onClick={() => onOpenChat(g.id)}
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
    if (err && otherChats.length === 0) return <p className="px-4 py-3 text-body text-acc">{err}</p>;
    if (live === null && otherChats.length === 0) return <p className="px-4 py-3 text-body text-dim">Loading…</p>;
    if (visibleLive.length === 0) return <p className="px-4 py-3 text-body text-dim">No active sessions.</p>;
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

  const controls = (
    <div
      className={`flex-none ${embedded ? "px-4 pt-3 pb-2" : "px-3 pt-2.5 pb-2.5 border-b border-line"} flex flex-col gap-2.5`}
    >
      {!embedded && (
        <div className="flex items-center gap-1.5">
          <h2 className="flex-1 m-0 pl-0.5 font-mono font-semibold text-reading text-ink flex items-center gap-2">
            <span>Sessions</span>
            {live !== null && <Chip>{`${live.length} live`}</Chip>}
          </h2>
          {controlledLive === undefined && (
            <IconButton
              label="Refresh sessions"
              size="sm"
              tone="plain"
              icon={<RotateCw size={15} />}
              onClick={loadLive}
            />
          )}
          {onNew && (
            <IconButton label="New chat" size="sm" tone="outline" icon={<SquarePen size={16} />} onClick={onNew} />
          )}
          {onCollapse && (
            <IconButton
              label="Collapse the list"
              size="sm"
              tone="outline"
              icon={<PanelLeftClose size={16} />}
              onClick={onCollapse}
            />
          )}
        </div>
      )}

      <label
        className={`flex items-center gap-2 ${embedded ? "h-11 px-3 rounded-xl" : "h-9 px-2.5 rounded-field"} bg-panel border border-line focus-within:border-acc`}
      >
        <Search size={embedded ? 17 : 15} className="text-dim flex-none" />
        <input
          data-chat-search
          type="search"
          aria-label="Filter sessions"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search sessions & wolts"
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

      {!noLiveSessions && (
        <div className="flex items-center justify-between gap-2">
          <span className="font-mono text-meta uppercase tracking-wider text-dim">Sort</span>
          <Switch label="Sort sessions" size="sm" value={sort} options={SORT_OPTIONS} onChange={setSort} />
        </div>
      )}

      {woltCounts.length > 1 && (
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
    </div>
  );

  const body = (
    <div className={embedded ? "pb-6" : "flex-1 min-h-0 overflow-y-auto overscroll-contain pb-4"}>
      {groupsMode === "unified" && sort !== "wolt" ? (
        (!noLiveSessions || visibleGroups.length > 0 || otherChats.length === 0) && (
          <section>
            {secHead(`Active · ${unifiedFeed.length}`, shadowCount > 0 ? `${shadowCount} background` : undefined)}
            {err && otherChats.length === 0 ? (
              <p className="px-4 py-3 text-body text-acc">{err}</p>
            ) : live === null && otherChats.length === 0 ? (
              <p className="px-4 py-3 text-body text-dim">Loading…</p>
            ) : unifiedFeed.length === 0 ? (
              <p className="px-4 py-3 text-body text-dim">No active sessions.</p>
            ) : (
              unifiedFeed.map((entry) => (entry.kind === "group" ? drawGroupRow(entry.chat) : drawLiveRow(entry.item)))
            )}
          </section>
        )
      ) : (
        <>
          {visibleGroups.length > 0 && (
            <section>
              {secHead(`Groups · ${visibleGroups.length}`)}
              {visibleGroups.map(drawGroupRow)}
            </section>
          )}
          {(!noLiveSessions || otherChats.length === 0) && (
            <section>
              {secHead(`Live · ${visibleLive.length}`, shadowCount > 0 ? `${shadowCount} background` : undefined)}
              {renderLiveRows()}
            </section>
          )}
        </>
      )}

      {otherChats.length > 0 &&
        (noLiveSessions ? (
          <section>
            {secHead(`Recent · ${otherChats.length}`)}
            {otherChats.map((c) => (
              <DirectChatRow
                key={c.id}
                chat={c}
                ctx={ctx}
                selected={c.id === current}
                compact={compact}
                creatureOf={creatureOf}
                onClick={() => onOpenChat(c.id)}
              />
            ))}
          </section>
        ) : (
          <div>
            <Press
              press="none"
              onClick={() => setShowOtherChats((v) => !v)}
              aria-expanded={expandOther}
              className={`w-full flex items-center gap-1.5 ${embedded ? "px-4 py-3" : "px-3 py-2.5"} border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui font-semibold cursor-pointer text-left`}
            >
              {expandOther ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
              <span>{`Recent chats · ${otherChats.length}`}</span>
            </Press>
            {expandOther &&
              otherChats.map((c) => (
                <DirectChatRow
                  key={c.id}
                  chat={c}
                  ctx={ctx}
                  selected={c.id === current}
                  compact={compact}
                  creatureOf={creatureOf}
                  onClick={() => onOpenChat(c.id)}
                />
              ))}
          </div>
        ))}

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
              <span className="flex-1 min-w-0">
                <b
                  className={`block truncate font-mono font-bold ${embedded ? "text-reading" : "text-body"}`}
                  style={{ color: woltColor(w.wolt, ctx.wolts) }}
                >
                  {w.wolt}
                </b>
                <span className={`block ${embedded ? "text-body" : "text-ui"} text-dim`}>Start a chat</span>
              </span>
            </Press>
          ))}
        </section>
      )}

      <div>
        <Press
          press="none"
          onClick={toggleEarlier}
          aria-expanded={showEarlier}
          className={`w-full flex items-center gap-1.5 ${embedded ? "px-4 py-3" : "px-3 py-2.5"} border-0 border-b border-line bg-transparent text-dim hover:bg-wash hover:text-ink font-mono text-ui font-semibold cursor-pointer text-left`}
        >
          {showEarlier ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          <span>{earlier !== null ? `Earlier sessions · ${visibleEarlier.length}` : "Earlier sessions"}</span>
        </Press>
        {showEarlier && (
          <div>
            {loadingEarlier ? (
              <p className="px-4 py-3 text-body text-dim">Loading earlier sessions…</p>
            ) : visibleEarlier.length === 0 ? (
              <p className="px-4 py-3 text-body text-dim">No stopped sessions listed.</p>
            ) : (
              visibleEarlier.map((item) => (
                <EarlierSessionRow
                  key={item.session.name}
                  item={item}
                  ctx={ctx}
                  resuming={resuming === item.session.name}
                  compact={compact}
                  creatureOf={creatureOf}
                  onResume={() => handleResume(item)}
                />
              ))
            )}
            {actionErr && <p className="px-4 pt-1.5 text-small text-acc">{actionErr}</p>}
          </div>
        )}
      </div>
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
      <section aria-label="Sessions">
        {controls}
        {body}
        {sheet}
      </section>
    );
  }

  return (
    <aside
      aria-label="Sessions"
      className={`${fill ? "flex-1 min-w-0" : "flex-none w-80"} h-full flex flex-col border-r border-line bg-paper`}
    >
      {controls}
      {body}
      {footer}
      {sheet}
    </aside>
  );
}
