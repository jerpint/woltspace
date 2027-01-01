// The desk as dockable tabs (dockview). A tab is a hollow frame; what it holds is picked by name ("chat",
// "site"), so anything can become a tab later (a terminal, an app, a page a wolt made).
// Dockview does the tabs, the drag to reorder, the drop beside another tab, the resizing and the saved layout:
// none of that is written here. A lodge on a screen 1100px or wider opens with it.
import { Switch } from "./ui/Switch";
import { IconButton } from "./ui/Button";
import { GroupSeatsBar } from "./GroupSeatsBar";
import { fetchSessions, type LodgeSession } from "./sessionsApi";
import { LIVE_STATUSES } from "./sessionsListModel";
import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type MutableRefObject,
  type ReactNode,
  type CSSProperties,
} from "react";
import {
  Map as MapIcon,
  Bell,
  BellOff,
  BellRing,
  ChevronDown,
  Columns2,
  FileText,
  Home as HomeIcon,
  PawPrint,
  Globe,
  MessageSquare,
  PanelLeft,
  PanelRight,
  RotateCcw,
  Rows2,
  SquareTerminal,
  X,
  XCircle,
} from "lucide-react";
import { Command } from "cmdk";
import {
  DockviewReact,
  Orientation,
  SplitviewReact,
  themeLight,
  type ISplitviewPanelProps,
  type SplitviewApi,
  type SplitviewReadyEvent,
  type DockviewApi,
  type DockviewGroupPanel,
  type DockviewReadyEvent,
  type IDockviewPanelHeaderProps,
  type IDockviewPanelProps,
} from "dockview-react";
import "dockview-react/dist/styles/dockview.css";
import { ChatView, LinkPill, type TermLink } from "./App";
import { ChatContinuationFooter, ChatSessionBar } from "./ChatSessionBar";
import { GentleButton } from "./GentleButton";
import { InstallCommand } from "./InstallSuggestion";
import { DeskList, LodgeHome, Members, Rail, TrayRail, TrayTabs, WoltsPage, titled, waits } from "./Lodge";
import { LiveGroup, LiveWolt } from "./LiveWolt";
import * as Popover from "@radix-ui/react-popover";
import { PageViewer } from "./Page";
import { LodgeMap } from "./LodgeMap";
import { Profile } from "./Profile";
import type { Chat } from "./Home";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import { woltName } from "./room";
import { starterWolt } from "./Welcome";
import type { Msg, State } from "./room";
import { buildSessionStream, replyCount, SessionContextBar } from "./SessionStream";
import { pickPreferredWoltChat } from "./sessionsListModel";
import { UnifiedWoltView } from "./UnifiedWoltView";
import { place as placeOf, terminalFor, type From, type Surface } from "./opener";
import { setSide, sideOf, useSide } from "./side";
import { everyVisible } from "./visible.js";

type Data = {
  state: State;
  ctx: Ctx;
  chats: Chat[];
  replies: Map<string, Msg[]>;
  seen?: Record<string, number>;
  say: (thread: string, text: string) => void;
  site: (wolt: string, answer?: (text: string) => void) => ReactNode; // answer: where words its site offers to send go
  composer: (chat: Chat) => ReactNode; // the desk's real message box, for one chat
  lodgeBase: string; // the lodge's own address, when this page may frame it (the room says so, as for a wolt's site): else ""
  lodgeLink?: TermLink; // how this page's own line to the lodge stands: the pill in a chat's bar, while the chat shows
  termHere?: string; // this page's own address, when the lodge's terminal page is here and may be framed (opener.ts terminalFor)
  toWolt: (wolt: string) => void; // a wolt picked on the Wolts page: its chat, or a new one with it
  openSession?: (wolt: string, session: string) => void;
  newSession?: (opts: { wolt: string; fromThread?: string; fromSession?: string }) => void;
  hello?: (wolt: string) => Promise<unknown>; // a new lodge's welcome card: say hi to the starter wolt
  newWith?: (wolt: string) => void;
  draftHere?: (wolt: string) => void; // a new chat with this wolt, shown where it was asked for (the map's popup), no tab  // a new chat with this wolt, even when there is one already (the wolt card's New chat)
  restoring?: boolean; // waiting on this device's saved voice outbox after a reload before pruning unsent tabs
  onActive: (thread: string) => void;
  markRead?: (thread: string, n: number) => void;
}; // onActive: the chat in use (it is read, and the sheets and the recorder act on it)
type Face = "chat" | "term";
const Live = createContext<
  | (Data & {
      card: (wolt: string) => void;
      face: (thread: string) => Face;
      setFace: (thread: string, v: Face) => void;
      side: (thread: string, show: (key: string) => void) => () => void;
    })
  | null
>(null); // what the tabs draw from: the same state the rest of the page has
const LIST_PIN = "lodge-sidebar"; // "0" once you hide it
const RAIL_W = "lodge-rail-width",
  RAIL_MIN = 300,
  RAIL_MAX = 520,
  RAIL_DEFAULT = 320, // how wide the bar is: yours to drag, remembered on this computer
  RAIL_HIDE = 240; // dragged narrower than this, the bar closes: no need to drag it all the way to the edge
const railWidth = (n: number) => Math.min(RAIL_MAX, Math.max(RAIL_MIN, Math.round(n) || RAIL_DEFAULT));
const SAVED = "lodge-dock-layout",
  LIST_W = "lodge-dock-list"; // remembered on this computer: the tabs' layout, and how wide you set the chat list
// The chat list and the tabs sit in a split (dockview's Splitview): the line between them drags, like the lines between
// panes. Each side is a slot the dock fills, so the split itself knows nothing of what is in it.
const Slots = createContext<{ list: ReactNode; tabs: ReactNode }>({ list: null, tabs: null });
const Slot = ({ params }: ISplitviewPanelProps<{ slot: "list" | "tabs" }>) => (
  <div className="h-full w-full min-h-0 min-w-0 flex">{useContext(Slots)[params.slot]}</div>
);
const SIDES = { slot: Slot };
const CHAT_TABS = 6,
  ROOM_ID = /^[0-9a-f]{32}$/,
  SIDE_ON = "lodge-dock-side",
  SIDE_W = "lodge-dock-side-w";
type Push = { state: "ask" | "on" | "off" | "none"; turnOn: () => void }; // this device's notifications (push.ts)

// A chat's tab holds the chat and, beside it, what its wolt shows you: its site and the pages it sent here.
// That side is the desk's own tray (TrayTabs, TrayRail), and the two sit in a split (dockview's Splitview), so the
// line between them drags. It all lives inside the tab: change tabs and the chat and its side change together.
const TabSides = createContext<{ chat: ReactNode; side: ReactNode }>({ chat: null, side: null });
const TabSide = ({ params }: ISplitviewPanelProps<{ slot: "chat" | "side" }>) => (
  <div className="h-full w-full min-h-0 min-w-0 flex">{useContext(TabSides)[params.slot]}</div>
);
const TAB_SIDES = { slot: TabSide };
const stored = (k: string, d: string) => {
  try {
    return localStorage.getItem(k) ?? d;
  } catch {
    return d;
  }
};
const store = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* not remembered */
  }
};
// A chat's terminal (opener.ts terminalFor: the session it talks to now). Framed, you can type in it, only when the
// lodge named its address as one this page may frame; else a link to it in the browser. One frame, one switch, for
// the chat tab and the map's popup alike.
const chatList = (d: { replies: Map<string, Msg[]> }, chat: Chat) => [chat.root, ...(d.replies.get(chat.id) || [])];
export const dockTerm = (
  d: { state: State; replies: Map<string, Msg[]>; lodgeBase: string; termHere?: string },
  chat: Chat,
) => terminalFor(chatList(d, chat), chat.wolt, d.lodgeBase, d.termHere, d.state.sessions?.[chat.id]);
function FaceSwitch({
  view,
  set,
  term,
  tall,
}: {
  view: Face;
  set: (v: Face) => void;
  term: { link: string; frame: string };
  tall?: boolean;
}) {
  const pad = tall ? "py-1" : "py-0.5";
  if (!term.frame) {
    const seg = (v: Face, label: string) => (
      <button
        type="button"
        onClick={() => set(v)}
        className={`px-2.5 ${pad} rounded-full border-0 font-mono text-small cursor-pointer ${view === v ? "bg-acc text-white" : "bg-transparent text-ink"}`}
      >
        {label}
      </button>
    );
    return (
      <span className="inline-flex p-0.5 rounded-full border border-line bg-surface">
        {seg("chat", "chat")}
        <a
          href={term.link}
          target="_blank"
          rel="noopener noreferrer"
          className={`px-2.5 ${pad} font-mono text-small text-ink no-underline`}
        >
          terminal ↗
        </a>
      </span>
    );
  }
  // both faces are here: two equal halves and one filled thumb that slides under the one that is on
  const slide = "duration-200 ease-out motion-reduce:transition-none";
  const key = (e: ReactKeyboardEvent) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    set(view === "chat" ? "term" : "chat");
  };
  const seg = (v: Face, label: string) => (
    <button
      type="button"
      role="radio"
      aria-checked={view === v}
      tabIndex={view === v ? 0 : -1}
      onClick={() => set(v)}
      className={`relative z-[1] px-2.5 ${pad} rounded-full border-0 bg-transparent font-mono text-small cursor-pointer transition-colors ${slide} ${view === v ? "text-white" : "text-ink"}`}
    >
      {label}
    </button>
  );
  return (
    <span
      role="radiogroup"
      aria-label="View"
      onKeyDown={key}
      className="relative inline-grid grid-cols-2 p-0.5 rounded-full border border-line bg-surface"
    >
      <span
        aria-hidden
        className={`absolute top-0.5 bottom-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-acc transition-transform ${slide} ${view === "term" ? "translate-x-full" : ""}`}
      />
      {seg("chat", "chat")}
      {seg("term", "terminal")}
    </span>
  );
}

function ChatTab({ params, api }: IDockviewPanelProps<{ thread: string }>) {
  const d = useContext(Live)!,
    to = useContext(Open)!,
    chat = d.chats.find((c) => c.id === params.thread || c.root.cid === params.thread);
  const stick = useRef<(on?: boolean) => void>(() => {});
  const wolt = chat && !chat.group ? chat.wolt : ""; // a group has no one wolt to own the side: it gets none, for now
  const pages = chat ? [chat.root, ...(d.replies.get(chat.id) || [])].flatMap((m) => (m.page ? [m.page] : [])) : [];
  // pages you closed in this chat's side: remembered on this computer. A page the wolt sends afterwards is a new one and shows.
  // the terminal of the session this chat talks to: the chat's other face, framed when the lodge allows it
  // In a group each wolt has its own session, so there is no one terminal: the one picked in the wolts' card shows.
  // Its terminal face shows the one you pick from the running ones, or all of them side by side.
  const groupId = chat?.group && d.state.lodge ? chat.id : "";
  const [groupRows, setGroupRows] = useState<LodgeSession[]>([]);
  useEffect(() => {
    if (!groupId) return;
    let gone = false;
    const ask = () =>
      void fetchSessions().then((rows) => {
        if (!gone && rows) setGroupRows(rows);
      });
    ask();
    const stop = everyVisible(ask, 10_000, ask);
    return () => {
      gone = true;
      stop();
    };
  }, [groupId]);
  const seats = (groupId && d.termHere ? d.state.groups?.[groupId]?.members || [] : []).flatMap((w) => {
    const ses = groupRows.find(
      (x) =>
        x.wolt === w &&
        (x.group === groupId || x.groups?.includes(groupId)) &&
        LIVE_STATUSES.has((x.status || "").toLowerCase()),
    );
    if (!ses) return [];
    const url = new URL("/tui", d.termHere);
    url.searchParams.set("session", ses.name);
    url.searchParams.set("view", "terminal");
    return [{ wolt: w, link: ses.terminal || url.href, frame: url.href }];
  });
  const ALL = "*";
  const [pick, setPick] = useState<string>(ALL); // the wolt whose terminal shows; ALL, the start, for every running one
  const tiles =
    pick === ALL
      ? seats
      : seats
          .filter((x) => x.wolt === pick)
          .concat(seats)
          .slice(0, 1);
  const term = chat && wolt ? dockTerm(d, chat) : seats[0] || { link: "", frame: "" };
  // what this chat's side is on and the pages you closed in it: the one memory the tray shares (side.ts), kept on this
  // device. A page the wolt sends afterwards is a new one and shows.
  const mem = useSide(params.thread),
    off = mem.off || [],
    at = mem.at || "";
  const setOff = (f: (was: string[]) => string[]) =>
    setSide(params.thread, { off: f(sideOf(params.thread).off || []) });
  // the side: the wolt's site and the pages it sent. Its terminal is the chat's other face (the switch on top), not a side tab
  const view = d.face(params.thread),
    setView = (v: Face) => d.setFace(params.thread, v);
  // the terminal is framed the first time its face is asked for, and from then on stays behind the chat, connected
  const showTerm = view === "term" && !!term.frame;
  const [termOn, setTermOn] = useState(false),
    [link, setLink] = useState<TermLink | null>(null);
  useEffect(() => {
    if (showTerm) setTermOn(true);
  }, [showTerm]);
  const items = [
    { key: "site", label: "Site" },
    ...[...new Map(pages.filter((x) => !off.includes(x.id)).map((x) => [x.title || x.id, x])).values()]
      .slice(-6)
      .reverse()
      .map((x) => ({ key: "p:" + x.id, label: x.title || "page" })),
  ]; // one tab per title: a page sent again under the same name takes the earlier one's place
  const [open, setOpen] = useState(() => stored(SIDE_ON, "1") === "1");
  // a tab that comes back on screen shows what you left it on; with nothing picked yet, the newest page, else the site
  const setAt = (k: string) => setSide(params.thread, { at: k });
  const here = items.some((t) => t.key === at) ? at : items.find((t) => t.key.startsWith("p:"))?.key || "site";
  // a page the wolt sends while you are here comes to the front by itself (not the ones that were already there)
  const known = useRef<Set<string> | null>(null);
  useEffect(() => {
    const now = new Set(pages.map((x) => x.id));
    if (known.current) {
      const fresh = [...now].filter((id) => !known.current!.has(id)).at(-1);
      if (fresh) {
        setAt("p:" + fresh);
        setOpen(true);
      }
    }
    known.current = now;
  }, [pages.map((x) => x.id).join("|")]);
  const split = useRef<SplitviewApi | null>(null);
  const fold = (on: boolean) => {
    setOpen(on);
    store(SIDE_ON, on ? "1" : "0");
  };
  // what the dock asks this side to show (opener.ts's "side"): brought out, on that tab, a page you had closed back
  useEffect(
    () =>
      d.side(params.thread, (k) => {
        setAt(k);
        if (k.startsWith("p:")) setOff((was) => was.filter((x) => x !== k.slice(2)));
        fold(true);
      }),
    [params.thread],
  );
  const box = useRef<HTMLDivElement>(null);
  // how wide the side is: what you last dragged it to, else a little under half; never so wide that the chat is squeezed
  const sideWidth = (all: number) =>
    Math.max(280, Math.min(Number(stored(SIDE_W, "0")) || Math.round(all * 0.45), all - 340));
  // a tab too narrow for the chat and a usable side shows the side folded to its strip, never squeezed into a sliver
  const [roomy, setRoomy] = useState(true);
  const fit = () => {
    const side = split.current?.getPanel("side"),
      all = box.current?.clientWidth || 0;
    if (!side || !all) return;
    const wide = all >= 300 + 280;
    setRoomy(wide);
    side.api.setSize({ size: openNow.current && wide ? sideWidth(all) : 36 });
  };
  const openNow = useRef(open);
  openNow.current = open;
  const sides = (e: SplitviewReadyEvent) => {
    split.current = e.api;
    e.api.addPanel({ id: "chat", component: "slot", params: { slot: "chat" }, minimumSize: 300 });
    e.api.addPanel({ id: "side", component: "slot", params: { slot: "side" }, minimumSize: 36 });
    for (const ms of [0, 120, 400]) window.setTimeout(fit, ms); // the split lays itself out first, over a few frames: the side is set once that has settled
  };
  // The side keeps its width and the chat takes the rest: when the tab's own room changes (the window, a pane's edge,
  // the tab coming on screen), and when the side is folded to its strip or brought back.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [!!chat, wolt]);
  useEffect(fit, [open]);
  // only a width you set by dragging the line is remembered
  const dragging = useRef(false);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const down = (e: PointerEvent) => {
      dragging.current = !!(e.target as HTMLElement).closest?.(".dv-sash");
    };
    const up = () => {
      if (!dragging.current) return;
      dragging.current = false;
      const w = split.current?.getPanel("side")?.api.width || 0;
      if (w >= 280) store(SIDE_W, String(Math.round(w)));
    };
    el.addEventListener("pointerdown", down, true);
    window.addEventListener("pointerup", up, true);
    return () => {
      el.removeEventListener("pointerdown", down, true);
      window.removeEventListener("pointerup", up, true);
    };
  }, [!!chat, wolt]);
  if (!chat)
    return <div className="h-full grid place-items-center bg-paper font-mono text-xs text-dim">This chat is gone.</div>;
  const toggle =
    chat.group && d.state.lodge ? (
      <div className="flex-none h-9 flex items-center gap-2 px-3 border-b border-line bg-pane-head">
        <GroupSeatsBar
          thread={chat.id}
          state={d.state}
          sessions={groupRows}
          controls
          onTerminal={(w, ses) => {
            // each wolt's terminal is its own session's: framed in this tab where the lodge's page may, else a browser tab
            if (d.termHere) {
              setPick(w);
              setView("term");
            } else if (ses.terminal) window.open(ses.terminal, "_blank", "noopener");
          }}
        />
        <span className="flex-1" />
        {/* whose terminal: asked only once the terminal's face is on, where it means something */}
        {showTerm && seats.length > 0 && (
          <span className="relative inline-flex flex-none items-center">
            <select
              aria-label="Whose terminal"
              value={pick === ALL && seats.length > 1 ? ALL : tiles[0]?.wolt || ""}
              onChange={(e) => setPick(e.target.value)}
              className="h-7 max-w-40 appearance-none pl-3 pr-8 rounded-full border border-line bg-surface font-mono text-small text-ink cursor-pointer"
            >
              {seats.map((x) => (
                <option key={x.wolt} value={x.wolt}>
                  {x.wolt}
                </option>
              ))}
              {seats.length > 1 && <option value={ALL}>show all</option>}
            </select>
            <ChevronDown aria-hidden="true" size={14} className="pointer-events-none absolute right-2.5 text-ink" />
          </span>
        )}
        {seats.length > 0 && <FaceSwitch view={view} set={setView} term={term} />}
      </div>
    ) : term.link ? (
      <div className="flex-none h-9 flex items-center justify-between gap-2 px-3 border-b border-line bg-pane-head">
        {/* one pill for both faces, on the left: the terminal's own connection while it shows, else this page's line to the lodge */}
        <LinkPill link={(showTerm && link) || d.lodgeLink || null} />
        <FaceSwitch view={view} set={setView} term={term} />
      </div>
    ) : null;
  const stream = d.state.lodge
    ? buildSessionStream(
        chat.id,
        d.chats.map((c) => c.root),
        d.replies,
        d.state,
        d.seen,
      )
    : null;
  const boundSession =
    (chat &&
      (d.state.sessions?.[chat.id] ||
        chat.root.session ||
        chatList(d, chat)
          .filter((m) => m.meta?.session)
          .at(-1)?.meta?.session)) ||
    "";
  const oneLine = !!(d.state.lodge && wolt && !chat.group);
  const shownLink = (showTerm && link) || d.lodgeLink || null;
  const lineDown = shownLink && shownLink.state !== "connected" ? shownLink : null;
  const talk = (
    <div data-talk className="relative flex-1 min-w-0 min-h-0 flex flex-col bg-paper text-ink">
      {/* one line at the head of a chat: who and what is on the other end, the switch to its terminal, a menu. A group,
          which has no one session, keeps the plain switch line. */}
      {!oneLine && toggle}
      {oneLine && (
        <ChatSessionBar
          right={term.link ? <FaceSwitch view={view} set={setView} term={term} /> : undefined}
          link={lineDown ? <LinkPill link={lineDown} /> : undefined}
          thread={chat.id}
          wolt={wolt}
          session={boundSession}
          state={d.state}
          terminal={term.link || undefined}
          onTerminal={term.frame ? () => setView(view === "term" ? "chat" : "term") : undefined}
          onNewSession={() => d.newSession?.({ wolt, fromThread: chat.id, fromSession: boundSession })}
          onOpenThread={(id) => to.chat(id)}
        />
      )}
      {/* a page tapped in this chat opens where opener.ts says: this tab's own side (in a group, which has none, a tab) */}
      <ChatView
        list={stream ? stream.list : [chat.root, ...(d.replies.get(chat.id) || [])]}
        replies={stream?.branchReplies}
        branches={stream?.branchIds}
        seen={d.seen}
        open={stream?.mode === "stream" ? (id) => to.chat(id) : undefined}
        divider={
          stream?.mode === "thread" && !stream.isDraft ? replyCount(d.replies.get(chat.id)) || undefined : undefined
        }
        header={
          stream ? (
            <SessionContextBar
              stream={stream}
              onOpenThread={(id) => to.chat(id)}
              onBackToSession={stream.parentChatId ? () => to.chat(stream.parentChatId) : undefined}
            />
          ) : undefined
        }
        ctx={{ ...d.ctx, openPage: (id: string) => to.open({ kind: "page", id, thread: chat.id }, "chat") }}
        state={d.state}
        stick={stick}
        place={chat.id}
        terminal={
          wolt && term.frame && (termOn || showTerm)
            ? { url: term.frame, wolt, shown: showTerm, onLink: setLink }
            : undefined
        }
      />
      {/* a group's terminals lie over its chat: one, or every running one in tiles. Once asked for they stay connected */}
      {groupId && (termOn || showTerm) && tiles.length > 0 && (
        <div
          data-group-terminals
          aria-hidden={!showTerm || undefined}
          className={`absolute inset-x-0 bottom-0 top-9 grid gap-px bg-line-strong transition-[opacity,visibility] duration-200 ease-out motion-reduce:transition-none ${tiles.length > 1 ? "grid-cols-2" : "grid-cols-1"} ${showTerm ? "opacity-100" : "opacity-0 invisible"}`}
        >
          {tiles.map((x, i) => (
            <div
              key={x.wolt}
              className={`relative min-w-0 min-h-0 bg-terminal ${tiles.length % 2 === 1 && tiles.length > 1 && i === tiles.length - 1 ? "col-span-2" : ""}`}
            >
              <iframe
                src={x.frame}
                title={`${x.wolt}'s terminal`}
                sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"
                referrerPolicy="no-referrer"
                allow="clipboard-read; clipboard-write"
                className="absolute inset-0 w-full h-full border-0 bg-terminal"
              />
              {tiles.length > 1 && (
                <span className="absolute top-1 right-2 px-1.5 rounded bg-black/60 font-mono text-label text-white pointer-events-none">
                  {x.wolt}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
      {d.state.lodge && wolt && !chat.group && (
        <ChatContinuationFooter thread={chat.id} wolt={wolt} state={d.state} onOpenThread={(id) => to.chat(id)} />
      )}
    </div>
  );
  const box2 = showTerm ? null : (
    <div data-composer className="flex-none relative border-t border-line">
      {d.composer(chat)}
    </div>
  ); // in the terminal you type into the terminal itself  // the message box, the whole width of the tab: under the chat and under its side
  if (!wolt)
    return (
      <div className="h-full min-h-0 flex flex-col">
        <div className="flex-1 min-h-0 flex">{talk}</div>
        {box2}
      </div>
    );
  const side =
    !open || !roomy ? (
      <TrayRail wolt={wolt} onOpen={() => fold(true)} />
    ) : (
      <div className="lodge-side flex-1 min-w-0 min-h-0 flex flex-col border-l border-line bg-paper">
        <TrayTabs
          items={items}
          at={here}
          wolt={wolt}
          site
          onPick={(k) => setAt(k)}
          onMin={() => fold(false)}
          onDrop={(k) => {
            const title = pages.find((x) => x.id === k.slice(2))?.title;
            setOff((was) => [
              ...was,
              ...pages.filter((x) => x.id === k.slice(2) || (!!title && x.title === title)).map((x) => x.id),
            ]);
          }}
        />
        <div className="flex-1 min-h-0 relative overflow-hidden [transform:translateZ(0)] [&_[aria-label='Close_the_page']]:hidden">
          {here === "site" ? (
            d.site(wolt, (text) => d.say(chat.id, text))
          ) : here.startsWith("p:") ? (
            <PageViewer
              key={here}
              docked
              bare
              id={here.slice(2)}
              mark={d.state.pages?.[here.slice(2)]}
              ctx={d.ctx}
              close={() => setAt("site")}
            />
          ) : null}
        </div>
      </div>
    );
  void api;
  return (
    <TabSides.Provider value={{ chat: talk, side }}>
      <div className="h-full min-h-0 flex flex-col">
        <div ref={box} className="flex-1 min-h-0">
          <SplitviewReact
            components={TAB_SIDES}
            onReady={sides}
            orientation={Orientation.HORIZONTAL}
            proportionalLayout={false}
            className="dockview-theme-light"
          />
        </div>
        {box2}
      </div>
    </TabSides.Provider>
  );
}

function SiteTab({ params }: IDockviewPanelProps<{ wolt: string }>) {
  const d = useContext(Live)!,
    dm = d.chats.find((c) => c.wolt === params.wolt && !c.group); // its words go to your chat with it
  return (
    <div className="h-full min-h-0 relative overflow-hidden bg-paper [transform:translateZ(0)]">
      {d.site(params.wolt, dm ? (text) => d.say(dm.id, text) : undefined)}
    </div>
  );
}

// A wolt's board was a tab once; a layout saved then still names one. It closes itself, so the rest of the layout stays.
function GoneTab({ api }: IDockviewPanelProps) {
  useEffect(() => {
    api.close();
  }, [api]);
  return null;
}

// A page a wolt sent in a chat, sealed exactly as it is in the chat.
function PageTab({ params, api }: IDockviewPanelProps<{ page: string }>) {
  const d = useContext(Live)!;
  return (
    <div className="h-full min-h-0 relative overflow-hidden bg-paper [transform:translateZ(0)] [&_[aria-label='Close_the_page']]:hidden">
      <PageViewer
        key={params.page}
        docked
        id={params.page}
        mark={d.state.pages?.[params.page]}
        ctx={d.ctx}
        close={() => api.close()}
      />
    </div>
  );
}

// The lodge's home and the page of your wolts, as tabs: the rail opens them here, among the chats.
function HomeTab() {
  const d = useContext(Live)!,
    to = useContext(Open)!;
  return (
    <div className="h-full min-h-0 flex overflow-hidden bg-paper">
      <LodgeHome state={d.state} chats={d.chats} onOpen={to.chat} onWolt={d.card} onHello={d.hello} />
    </div>
  );
}
// The map tab: a wolt you click pops up over the map with one switch for its chat and its terminal; the map
// stays. Its left edge drags to make it wider or narrower (remembered on this computer). With no chat yet it offers to start one.
const POP_W = "lodge.mapPopWidth";
function MapTab() {
  const d = useContext(Live)!,
    to = useContext(Open)!;
  const [pop, setPop] = useState(""),
    [view, setView] = useState<Face>("chat"),
    stick = useRef<(on?: boolean) => void>(() => {});
  const [termOn, setTermOn] = useState(false),
    [link, setLink] = useState<TermLink | null>(null);
  useEffect(() => {
    if (view === "term") setTermOn(true);
  }, [view]);
  const [width, setWidth] = useState(() => Math.max(340, Number(stored(POP_W, "440")) || 440));
  // pop: the wolt clicked. A click always opens the same popup: its chat, or a way to start one when there is none yet
  const pick = (w: string) => {
    picked.current = performance.now();
    setPop(w);
    setView("chat");
    setTermOn(false);
    setLink(null);
  };
  // a click on the map outside the popup closes it; a drag (looking around) does not, and a click on a wolt opens that one
  const picked = useRef(0),
    down = useRef<{ x: number; y: number } | null>(null);
  const outDown = (e: React.PointerEvent) => {
    down.current = (e.target as HTMLElement).closest(".map-pop, button") ? null : { x: e.clientX, y: e.clientY };
  };
  const outUp = (e: React.PointerEvent) => {
    const d0 = down.current;
    down.current = null;
    if (!d0 || Math.hypot(e.clientX - d0.x, e.clientY - d0.y) > 6) return;
    const at = performance.now();
    window.setTimeout(() => {
      if (picked.current < at - 5) setPop("");
    }, 80);
  };
  const chat = pop ? d.chats.find((c) => c.wolt === pop && !c.group) : undefined;
  useEffect(() => {
    if (pop && !chat) d.draftHere?.(pop);
  }, [pop, !!chat]); // a wolt you don't chat with yet: its new chat, right here
  useEffect(() => {
    if (!pop) return;
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") setPop("");
    };
    addEventListener("keydown", k);
    return () => removeEventListener("keydown", k);
  }, [pop]);
  // the left edge: drag it and the popup follows the pointer, between a narrow chat and most of the map
  const grab = (e: React.PointerEvent) => {
    e.preventDefault();
    const x0 = e.clientX,
      w0 = width,
      max = (e.currentTarget.closest(".map-pop")?.parentElement?.clientWidth || 1200) - 40;
    let now = w0;
    const mv = (ev: PointerEvent) => {
      now = Math.min(max, Math.max(340, w0 + x0 - ev.clientX));
      setWidth(now);
    };
    const up = () => {
      removeEventListener("pointermove", mv);
      removeEventListener("pointerup", up);
      store(POP_W, String(Math.round(now)));
    };
    addEventListener("pointermove", mv);
    addEventListener("pointerup", up);
  };
  const list = chat ? chatList(d, chat) : [];
  const term = chat ? dockTerm(d, chat) : { link: "", frame: "" },
    showTerm = view === "term" && !!term.frame;
  const openTerminal = (place: string, wolt: string) => {
    if (!chat || place !== chat.id || wolt !== chat.wolt) return undefined;
    const p = placeOf({ kind: "terminal", wolt, thread: chat.id }, { layout: "dock", from: "map", terminal: term });
    if (p.at === "face" && p.in === "popup") return () => setView("term");
    return d.ctx.openTerminal?.(place, wolt);
  };
  return (
    <div
      className="h-full min-h-0 flex overflow-hidden relative"
      onPointerDownCapture={pop ? outDown : undefined}
      onPointerUpCapture={pop ? outUp : undefined}
    >
      <LodgeMap tab state={d.state} chats={d.chats} onWolt={d.toWolt} onCard={pick} />
      {pop && (
        <div
          className="map-pop absolute z-20 right-3 top-14 bottom-3 max-w-[calc(100%-24px)] flex flex-col rounded-2xl overflow-hidden bg-paper text-ink border border-line shadow-dock-float animate-[fadein_.15s_ease-out]"
          style={{ width }}
        >
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Drag to resize"
            title="Drag to resize"
            onPointerDown={grab}
            className="absolute left-0 top-0 bottom-0 w-2 z-10 cursor-ew-resize hover:bg-acc-edge"
          />
          <div className="flex-none flex items-center gap-2 pl-3 pr-1.5 py-2 border-b border-line bg-pane-head">
            {/* the wolt's card, for now the usual one over the page: a better place for it is still to be found */}
            <button
              type="button"
              title={`${pop}'s card`}
              onClick={() => d.card(pop)}
              className="min-w-0 flex items-center gap-2 -ml-1 pl-1 pr-2 py-0.5 rounded-lg border-0 bg-transparent text-ink cursor-pointer hover:bg-wash"
            >
              <img
                src={woltFace(pop, d.state.members.wolts.find((x) => x.wolt === pop)?.creature)}
                alt=""
                className="pixel w-7 h-7"
              />
              <b className="text-body truncate">{pop}</b>
            </button>
            {chat && term.link ? (
              <>
                <LinkPill link={(showTerm && link) || d.lodgeLink || null} />
                <span className="ml-auto">
                  <FaceSwitch view={view} set={setView} term={term} tall />
                </span>
              </>
            ) : (
              <span className="ml-auto" />
            )}
            {chat && (
              <IconButton
                press="none"
                label="Open as a tab"
                onClick={() => {
                  setPop("");
                  to.chat(chat.id);
                }}
                icon={<PanelRight size={16} />}
              />
            )}
            <IconButton
              press="none"
              label="Close"
              title="Close (Esc)"
              onClick={() => setPop("")}
              icon={<X size={18} />}
            />
          </div>
          {!chat ? (
            <div className="flex-1 min-h-0 grid place-items-center p-6 text-center">
              <div>
                <p className="m-0 mb-3 text-body text-ink-soft">
                  No chat with <b className="text-ink">{pop}</b> yet.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    const w = pop;
                    setPop("");
                    (d.newWith || d.toWolt)(w);
                  }}
                  className="h-10 px-4 rounded-full border-0 bg-acc text-white font-mono text-ui font-semibold cursor-pointer"
                >
                  Start a chat
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="flex-1 min-h-0 flex flex-col">
                {(() => {
                  const stream = d.state.lodge
                    ? buildSessionStream(
                        chat.id,
                        d.chats.map((c) => c.root),
                        d.replies,
                        d.state,
                        d.seen,
                      )
                    : null;
                  return (
                    <ChatView
                      list={stream ? stream.list : list}
                      replies={stream?.branchReplies}
                      branches={stream?.branchIds}
                      seen={d.seen}
                      open={stream?.mode === "stream" ? (id) => to.chat(id) : undefined}
                      divider={
                        stream?.mode === "thread" && !stream.isDraft
                          ? replyCount(d.replies.get(chat.id)) || undefined
                          : undefined
                      }
                      header={
                        stream ? (
                          <SessionContextBar
                            stream={stream}
                            onOpenThread={(id) => to.chat(id)}
                            onBackToSession={stream.parentChatId ? () => to.chat(stream.parentChatId) : undefined}
                          />
                        ) : undefined
                      }
                      ctx={{ ...d.ctx, openTerminal }}
                      state={d.state}
                      stick={stick}
                      place={chat.id}
                      terminal={
                        term.frame && (termOn || showTerm)
                          ? { url: term.frame, wolt: chat.wolt, shown: showTerm, onLink: setLink }
                          : undefined
                      }
                    />
                  );
                })()}
              </div>
              {!showTerm && <div className="flex-none relative border-t border-line">{d.composer(chat)}</div>}
            </>
          )}
        </div>
      )}
    </div>
  );
}
function WoltsTab() {
  const d = useContext(Live)!;
  return (
    <div className="h-full min-h-0 flex overflow-hidden bg-paper">
      <WoltsPage state={d.state} ctx={d.ctx} chats={d.chats} strip={null} onWolt={d.card} onMade={d.toWolt} />
    </div>
  );
}

function WoltChatTab({ params }: IDockviewPanelProps<{ woltChat: string; focus?: string }>) {
  const d = useContext(Live);
  const to = useContext(Open);
  const wolt = params.woltChat;
  const [focus, setFocus] = useState<string | null>(params.focus || null);
  const [target, setTarget] = useState<string>(params.focus || "");
  const [link, setLink] = useState<TermLink | null>(null);
  const [termOn, setTermOn] = useState(false);
  const stick = useRef<(on?: boolean) => void>(() => {});

  useEffect(() => {
    if (params.focus !== undefined) {
      setFocus(params.focus || null);
      if (params.focus) setTarget(params.focus);
    }
  }, [params.focus]);

  const focusedChat = focus && d ? d.chats.find((c) => c.id === focus) : undefined;
  const term = focusedChat && d ? dockTerm(d, focusedChat) : { link: "", frame: "" };
  const face: Face = focusedChat && d ? d.face(focusedChat.id) : "chat";
  const showTerm = Boolean(focusedChat && face === "term" && term.frame);
  const setView = (v: Face) => {
    if (!focusedChat || !d) return;
    if (v === "term") setTermOn(true);
    d.setFace(focusedChat.id, v);
  };
  useEffect(() => {
    if (face === "term" && term.frame) setTermOn(true);
  }, [face, term.frame]);

  if (!d || !to) return null;

  return (
    <div className="h-full min-h-0 flex flex-col">
      <UnifiedWoltView
        wolt={wolt}
        focusChatId={focus}
        targetChatId={target}
        state={d.state}
        chats={d.chats}
        replies={d.replies}
        onFocusChat={(id) => {
          setFocus(id);
          if (id) setTarget(id);
        }}
        onTargetChat={setTarget}
        onOpenThread={(id) => to.chat(id)}
        onNewSession={(opts) => d.newSession?.(opts)}
        onMarkRead={d.markRead}
        hideComposer={showTerm}
        renderFocusBar={(focusChat, focusSession) => {
          const shownLink = (showTerm && link) || d.lodgeLink || null;
          const lineDown = shownLink && shownLink.state !== "connected" ? shownLink : null;
          return (
            <ChatSessionBar
              right={term.link ? <FaceSwitch view={face} set={setView} term={term} /> : undefined}
              link={lineDown ? <LinkPill link={lineDown} /> : undefined}
              thread={focusChat.id}
              wolt={wolt}
              session={focusSession}
              state={d.state}
              terminal={term.link || undefined}
              onTerminal={term.frame ? () => setView(face === "term" ? "chat" : "term") : undefined}
              onNewSession={() => d.newSession?.({ wolt, fromThread: focusChat.id, fromSession: focusSession })}
              onOpenThread={(id) => to.chat(id)}
            />
          );
        }}
        renderFeed={({ list, place: feedPlace, focusChat, unifiedMeta, targetThreadId, onPickSession }) => (
          <ChatView
            list={list}
            seen={d.seen}
            ctx={{
              ...d.ctx,
              openPage: (id: string) => to.open({ kind: "page", id, thread: focusChat?.id || targetThreadId }, "chat"),
            }}
            state={d.state}
            stick={stick}
            place={feedPlace}
            unifiedMeta={unifiedMeta}
            targetThreadId={targetThreadId}
            onPickSession={onPickSession}
            terminal={
              focusChat && term.frame && (termOn || showTerm)
                ? { url: term.frame, wolt, shown: showTerm, onLink: setLink }
                : undefined
            }
          />
        )}
        renderComposer={(targetChat) => <div className="border-t border-line">{d.composer(targetChat)}</div>}
      />
    </div>
  );
}

const KINDS = {
  chat: ChatTab,
  woltChat: WoltChatTab,
  site: SiteTab,
  board: GoneTab,
  page: PageTab,
  home: HomeTab,
  wolts: WoltsTab,
  map: MapTab,
};
// What the dock opens, where opener.ts says. open() takes a page, a site or a terminal; a page or site asked from a
// one-wolt chat goes to that chat's own side.
export type Shown = Extract<Surface, { kind: "page" | "site" | "terminal" }>;
type Opens = { chat: (id: string) => void; open: (s: Shown, from: From) => void };
const Open = createContext<Opens | null>(null);
const pagesOf = (all: Msg[]) => {
  const seen = new Map<string, { id: string; title: string; wolt: string }>();
  for (const m of all)
    if (m.page) seen.set(m.page.id, { id: m.page.id, title: m.page.title || "page", wolt: m.wolt || "" });
  return [...seen.values()].reverse();
};

// A tab's label, dressed like the desk's own tabs: the wolt's face, a dot when it works (green) or waits on you (amber),
// its name in its colour when the tab is the open one. Dockview still owns the tab itself: its place, its drag, its drop.
function TabLabel({
  api,
  params,
}: IDockviewPanelHeaderProps<{ thread?: string; woltChat?: string; wolt?: string; page?: string }>) {
  const d = useContext(Live)!;
  const [on, setOn] = useState(api.isVisible); // the tab shown in its own group, whether or not that group is the one in use
  useEffect(() => {
    const sub = api.onDidVisibilityChange((e) => setOn(e.isVisible));
    return () => sub.dispose();
  }, [api]);
  const [card, setCard] = useState(false),
    timer = useRef(0); // the hover card: what this chat is, after a short rest of the pointer
  const pg = params.page ? pagesOf(d.ctx.all).find((x) => x.id === params.page) : undefined;
  const c = params.thread ? d.chats.find((x) => x.id === params.thread || x.root.cid === params.thread) : undefined;
  const unifiedWolt = params.woltChat || "";
  const unifiedChats = unifiedWolt ? d.chats.filter((x) => !x.group && x.wolt === unifiedWolt) : [];
  const unifiedUnread = unifiedChats.reduce((sum, x) => sum + (x.unread || 0), 0);
  const unifiedWait = unifiedChats.some(waits);
  const unifiedFresh = unifiedChats.some((x) => x.fresh);
  const wolt = c ? (c.group ? c.group[0] : c.wolt) : unifiedWolt || params.wolt || pg?.wolt || "";
  const busy = unifiedWolt ? !!d.state.working?.[unifiedWolt] : !!c && !c.group && !!d.state.working?.[c.wolt];
  const wait = unifiedWolt ? unifiedWait : !!c && waits(c);
  const creatureOf = (w: string) => d.ctx.wolts.find((x) => x.wolt === w)?.creature;
  const session = c ? c.last.meta?.session || c.root.meta?.session || "" : "";
  const hover = (v: boolean) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCard(v), v ? 350 : 80);
  };
  // a chat's tab is the wolt and its name, nothing more; the chat's title, its session and its members are on hover.
  // Only the open tab keeps room for its ×; on the others the × shows over the tab's end while the pointer is on it.
  return (
    <Popover.Root open={!!c && card}>
      <Popover.Anchor asChild>
        <div
          className={`relative h-full flex items-center gap-1.5 pl-1.5 ${on ? "pr-1" : "pr-2.5"} max-w-[220px] select-none`}
          onPointerEnter={() => hover(true)}
          onPointerLeave={() => hover(false)}
          onPointerDown={() => hover(false)}
          title={
            c
              ? undefined
              : unifiedWolt
                ? `${woltName(unifiedWolt, d.ctx.wolts)} · all sessions`
                : pg
                  ? pg.title
                  : `${woltName(wolt, d.ctx.wolts)}'s site`
          }
        >
          {/* the wolt itself, alive (commie's LiveWolt): its window and what moves in it tell working, waiting on you, resting;
        a group shows its wolts side by side, each alive on its own; the count of new messages sits on the corner */}
          <span className={`flex-none flex ${on ? "" : "opacity-90"}`}>
            {c?.group ? (
              <LiveGroup
                unread={c.unread || 0}
                wolts={c.group.map((w) => ({
                  wolt: w,
                  creature: creatureOf(w),
                  color: voiceInk(woltColor(w, d.ctx.wolts)),
                  working: !!d.state.working?.[w],
                }))}
              />
            ) : (
              <LiveWolt
                wolt={wolt}
                creature={creatureOf(wolt)}
                state={wait ? "waiting" : busy ? "working" : "idle"}
                color={woltColor(wolt, d.ctx.wolts)}
                unread={unifiedWolt ? unifiedUnread : c?.unread || 0}
                size={30}
              />
            )}
          </span>
          <span
            className={`min-w-0 truncate font-mono text-small ${on ? "font-semibold" : c?.fresh || unifiedFresh ? "font-semibold text-ink" : "text-ink-soft"}`}
            style={on && !c?.group ? { color: voiceInk(woltColor(wolt, d.ctx.wolts)) } : undefined}
          >
            {c ? (
              <>
                {c.group ? <Members names={c.group} ctx={d.ctx} plain={!on} /> : woltName(c.wolt, d.ctx.wolts)}
                {/* two chats with one wolt: each tab says which session it talks to */}
                {c.tag && <span className="font-normal text-dim"> · {c.tag}</span>}
              </>
            ) : unifiedWolt ? (
              woltName(unifiedWolt, d.ctx.wolts)
            ) : api.id === "home" ? (
              <>
                <HomeIcon size={12} className="inline -mt-0.5 text-dim" /> home
              </>
            ) : api.id === "wolts" ? (
              <>
                <PawPrint size={12} className="inline -mt-0.5 text-dim" /> wolts
              </>
            ) : api.id === "map" ? (
              <>
                <MapIcon size={12} className="inline -mt-0.5 text-dim" /> map
              </>
            ) : params.thread ? (
              <span className="font-normal text-dim">chat gone</span>
            ) : pg || params.page ? (
              <>
                <FileText size={11} className="inline -mt-0.5 text-dim" /> {pg?.title || "page"}
              </>
            ) : (
              <>
                {wolt}
                <span className="font-normal text-dim">
                  {" "}
                  · <Globe size={11} className="inline -mt-0.5" /> site
                </span>
              </>
            )}
          </span>
          <button
            type="button"
            aria-label="Close this tab"
            title="Close tab"
            onPointerDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              e.stopPropagation();
              api.close();
            }}
            className={`flex-none w-5 h-5 place-items-center rounded-md border-0 text-dim cursor-pointer hover:text-ink ${
              on
                ? "grid bg-transparent hover:bg-wash-strong"
                : "hidden [.dv-tab:hover_&]:grid focus:grid absolute right-1 bg-chrome shadow-[-8px_0_8px_var(--color-chrome)]"
            }`}
          >
            <X size={13} />
          </button>
        </div>
      </Popover.Anchor>
      {c && (
        <Popover.Portal>
          <Popover.Content
            side="bottom"
            align="start"
            sideOffset={4}
            onOpenAutoFocus={(e) => e.preventDefault()}
            className="z-popover w-[260px] rounded-xl border border-line bg-panel text-ink shadow-[0_8px_28px_#18100a2e] px-3 py-2.5 pointer-events-none"
          >
            <div
              className="font-mono text-ui font-bold"
              style={!c.group ? { color: voiceInk(woltColor(c.wolt, d.ctx.wolts)) } : undefined}
            >
              {c.group ? c.group.join(", ") : woltName(c.wolt, d.ctx.wolts)}
              {!c.group && creatureOf(c.wolt) && (
                <span className="ml-1.5 font-normal text-meta text-dim">{creatureOf(c.wolt)}</span>
              )}
            </div>
            {titled(c) && <div className="mt-1 text-ui leading-snug">{titled(c)}</div>}
            {session && <div className="mt-1.5 font-mono text-meta text-dim">session {session}</div>}
            {(c.unread || 0) > 0 && <div className="mt-1 font-mono text-meta text-acc">{c.unread} new</div>}
          </Popover.Content>
        </Popover.Portal>
      )}
    </Popover.Root>
  );
}
const chatTitle = (c: Chat) => {
  const about = (c.root.title || c.root.text || "").replace(/\s+/g, " ").trim();
  return (
    (c.group ? c.group.join(", ") : c.wolt) +
    (about ? " · " + (about.length > 26 ? about.slice(0, 25) + "…" : about) : "")
  );
};

// ⌘K: one menu for everything in the dock. Type a few letters, arrows, Enter. The menu itself (filtering, keys, focus,
// screen reader names) is cmdk; what it lists is ours: the chats, each wolt's site and terminal, pages, and tab moves.
function Palette({
  open,
  onOpen,
  api,
  to,
  openChat,
  toggleList,
  newChat,
  push,
  reset,
}: {
  open: boolean;
  onOpen: (on: boolean) => void;
  api: DockviewApi | null;
  to: Opens;
  openChat: (id: string) => void;
  toggleList: () => void;
  newChat: () => void;
  push: Push;
  reset: () => void;
}) {
  const d = useContext(Live)!;
  const run = (f: () => void) => () => {
    onOpen(false);
    f();
  };
  const active = api?.activePanel;
  const item =
    "flex items-center gap-2.5 px-2.5 py-2 rounded-lg font-mono text-ui text-ink cursor-pointer data-[selected=true]:bg-acc-select data-[disabled=true]:opacity-40";
  const group =
    "[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-meta [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:text-dim";
  return (
    <Command.Dialog
      open={open}
      onOpenChange={onOpen}
      label="Do anything"
      loop
      overlayClassName="fixed inset-0 z-palette-scrim bg-scrim-light"
      contentClassName="fixed left-1/2 top-[14vh] z-palette w-[min(620px,92vw)] -translate-x-1/2 rounded-2xl border border-line bg-panel text-ink shadow-palette overflow-hidden"
    >
      <Command.Input
        autoFocus
        placeholder="Open a chat, a site, a terminal… or move this tab"
        className="w-full border-0 border-b border-line bg-transparent px-4 py-3.5 font-mono text-body text-ink outline-none placeholder:text-dim"
      />
      <Command.List className="max-h-[52vh] overflow-y-auto p-1.5">
        <Command.Empty className="px-3 py-6 text-center font-mono text-small text-dim">
          Nothing by that name.
        </Command.Empty>
        {active && (
          <Command.Group heading="this tab" className={group}>
            <Command.Item
              className={item}
              value="split right side by side"
              onSelect={run(() => active.api.moveTo({ group: active.group, position: "right" }))}
            >
              <Columns2 size={15} className="text-dim" />
              Split right
            </Command.Item>
            <Command.Item
              className={item}
              value="split down stacked below"
              onSelect={run(() => active.api.moveTo({ group: active.group, position: "bottom" }))}
            >
              <Rows2 size={15} className="text-dim" />
              Split down
            </Command.Item>
            <Command.Item className={item} value="close this tab" onSelect={run(() => active.api.close())}>
              <X size={15} className="text-dim" />
              Close this tab
            </Command.Item>
            <Command.Item
              className={item}
              value="close other tabs"
              onSelect={run(() => {
                for (const p of [...(api?.panels || [])]) if (p.id !== active.id) p.api.close();
              })}
            >
              <XCircle size={15} className="text-dim" />
              Close the other tabs
            </Command.Item>
          </Command.Group>
        )}
        <Command.Group heading="chats" className={group}>
          {d.chats.map((c) => (
            <Command.Item
              key={c.id}
              className={item}
              value={`chat ${c.group ? c.group.join(" ") : c.wolt} ${titled(c) || ""} ${c.id}`}
              onSelect={run(() => openChat(c.id))}
            >
              <img src={woltFace(c.group ? c.group[0] : c.wolt)} alt="" className="pixel flex-none w-[18px] h-[18px]" />
              <span className="flex-none font-semibold">
                {c.group ? c.group.join(", ") : woltName(c.wolt, d.ctx.wolts)}
              </span>
              <span className="min-w-0 flex-1 truncate text-dim">{titled(c)}</span>
              {waits(c) && <i className="flex-none w-2 h-2 rounded-full bg-waiting" />}
            </Command.Item>
          ))}
        </Command.Group>
        <Command.Group heading="wolts" className={group}>
          {d.state.members.wolts.flatMap((w) => [
            <Command.Item
              key={"s" + w.wolt}
              className={item}
              value={`site ${w.wolt}`}
              onSelect={run(() => to.open({ kind: "site", wolt: w.wolt }, "palette"))}
            >
              <Globe size={15} className="text-dim" />
              {w.display_name || w.wolt}
              <span className="text-dim">site</span>
            </Command.Item>,
            ...((dm) => {
              const t = dm ? dockTerm(d, dm) : null; // the terminal of your chat with it
              return dm && t?.link
                ? [
                    <Command.Item
                      key={"t" + w.wolt}
                      className={item}
                      value={`terminal ${w.wolt}`}
                      onSelect={run(() => to.open({ kind: "terminal", wolt: w.wolt, thread: dm.id }, "palette"))}
                    >
                      <SquareTerminal size={15} className="text-dim" />
                      {w.display_name || w.wolt}
                      <span className="text-dim">terminal{t.frame ? " · in its chat" : " · opens in the browser"}</span>
                    </Command.Item>,
                  ]
                : [];
            })(d.chats.find((c) => c.wolt === w.wolt && !c.group)),
          ])}
        </Command.Group>
        {pagesOf(d.ctx.all).length > 0 && (
          <Command.Group heading="pages sent in chats" className={group}>
            {pagesOf(d.ctx.all)
              .slice(0, 40)
              .map((p) => (
                <Command.Item
                  key={p.id}
                  className={item}
                  value={`page ${p.title} ${p.wolt} ${p.id}`}
                  onSelect={run(() => to.open({ kind: "page", id: p.id }, "palette"))}
                >
                  <FileText size={15} className="text-dim" />
                  <span className="min-w-0 flex-1 truncate">{p.title}</span>
                  <span className="flex-none text-dim">{woltName(p.wolt, d.ctx.wolts)}</span>
                </Command.Item>
              ))}
          </Command.Group>
        )}
        <Command.Group heading="the dock" className={group}>
          <Command.Item
            className={item}
            value="notifications bell push turn on"
            disabled={push.state !== "ask"}
            onSelect={run(() => {
              if (push.state === "ask") push.turnOn();
            })}
          >
            {push.state === "on" ? (
              <BellRing size={15} className="text-acc" />
            ) : push.state === "ask" ? (
              <Bell size={15} className="text-acc" />
            ) : (
              <BellOff size={15} className="text-dim" />
            )}
            Notifications
            <span className="text-dim">
              {push.state === "on"
                ? "on for this device"
                : push.state === "ask"
                  ? "press Enter to turn on for this device"
                  : push.state === "none"
                    ? "this lodge phone can't send them"
                    : "off or blocked in this browser"}
            </span>
          </Command.Item>
          <Command.Item className={item} value="reset layout clean start close all panes tabs" onSelect={run(reset)}>
            <RotateCcw size={15} className="text-dim" />
            Reset layout<span className="text-dim">one chat, its viewport beside it</span>
          </Command.Item>
          <Command.Item className={item} value="show hide chat list messages" onSelect={run(toggleList)}>
            <PanelLeft size={15} className="text-dim" />
            Show or hide the chat list
          </Command.Item>
          <Command.Item className={item} value="new chat" onSelect={run(newChat)}>
            <MessageSquare size={15} className="text-dim" />
            New chat
          </Command.Item>
          <InstallCommand className={item} done={() => onOpen(false)} />
        </Command.Group>
      </Command.List>
    </Command.Dialog>
  );
}

export default function Dock({
  first,
  overlays,
  bridge,
  thread,
  newChat,
  apps,
  wolves,
  settings,
  shell,
  push,
  ...data
}: Data & {
  first: string[];
  overlays: ReactNode;
  thread: string;
  newChat: () => void;
  apps: () => void;
  wolves?: () => void; // a lodge phone: the wolves sheet, left out for a shared room, which has none
  settings?: () => void; // a lodge phone: the lodge's settings sheet
  shell?: () => void; // a lodge phone: the lodge's own shell, over the page
  push: Push;
  bridge: MutableRefObject<{
    open: (s: Shown, from: From) => void;
    watch: (thread: string) => void;
  } | null>;
}) {
  const api = useRef<DockviewApi | null>(null),
    live = useRef(data);
  live.current = data;
  const [current, setCurrent] = useState("");
  const [currentWolt, setCurrentWolt] = useState("");
  // the bar with the chat list: shown beside the tabs, or hidden. Its button, ⌘B, or dragging its edge to nothing hides it
  const [railW, setRailW] = useState(() => {
    try {
      return railWidth(Number(localStorage.getItem(RAIL_W)));
    } catch {
      return RAIL_DEFAULT;
    }
  });
  const railKept = useRef(RAIL_DEFAULT);
  const [railDrag, setRailDrag] = useState(0); // while its edge is dragged: how wide the pointer asks for, before the limits
  const keepRailW = (w: number) => {
    const next = railWidth(w);
    setRailW(next);
    try {
      localStorage.setItem(RAIL_W, String(next));
    } catch {
      // not remembered: the width still holds until the page is closed
    }
  };
  const [list, setListNow] = useState(() => {
    try {
      return localStorage.getItem(LIST_PIN) !== "0"; // shown until you hide it
    } catch {
      return true;
    }
  });
  const setList = (v: boolean | ((on: boolean) => boolean)) =>
    setListNow((on) => {
      const next = typeof v === "function" ? v(on) : v;
      try {
        localStorage.setItem(LIST_PIN, next ? "1" : "0");
      } catch {
        /* not remembered */
      }
      return next;
    });
  const toggleBar = useRef(() => {});
  toggleBar.current = () => setList((on) => !on);
  const [palette, setPalette] = useState(false);
  const [spot, setSpot] = useState<"home" | "messages" | "wolts" | "map">("messages"); // what the rail lights up: the tab in use
  // The rail's places (Home, Wolts, the map) are not tabs: one shows over the whole desk, and the tabs wait under it
  // as they were. Messages, or anything that opens a chat, puts it away.
  const [over, setOver] = useState<"" | "home" | "wolts" | "map">("");
  const setHomeOn = (on: boolean) => setOver(on ? "home" : "");
  // a new lodge (no chat yet, its starter wolt waiting) opens on Home, where the welcome card is
  const welcomed = useRef(false);
  useEffect(() => {
    if (welcomed.current) return;
    welcomed.current = true; // looked at once, when the desk first opens
    if (!data.chats.length && starterWolt(data.state)) setOver("home");
  }, [data.chats.length, data.state]);
  const away =
    <T extends unknown[]>(f: (...a: T) => void) =>
    (...a: T) => {
      setOver("");
      f(...a);
    };
  const [chatNow, setChatNow] = useState(""); // the chat last in use: a chat opened from the list lands beside it
  // a clean start: every pane and tab closed, then the chat you were in (or the one that waits on you most recently), and its viewport
  const reset = () => {
    const a = api.current;
    if (!a) return;
    const keep = chatNow || current || data.chats[0]?.id || "";
    a.clear();
    try {
      localStorage.removeItem(SAVED);
    } catch {
      /* nothing to forget */
    }
    shownFor.current = keep;
    if (keep) {
      openChat(keep);
      setChatNow(keep);
      setCurrent(keep);
    }
  };
  const split = useRef<SplitviewApi | null>(null);
  const sides = (e: SplitviewReadyEvent) => {
    split.current = e.api;
    let w = 320;
    try {
      w = Math.min(640, Math.max(240, Number(localStorage.getItem(LIST_W)) || 320));
    } catch {
      /* the default width */
    }
    const listSide = e.api.addPanel({
      id: "list",
      component: "slot",
      params: { slot: "list" },
      size: w,
      minimumSize: 240,
      maximumSize: 640,
    });
    e.api.addPanel({ id: "tabs", component: "slot", params: { slot: "tabs" }, minimumSize: 360 });
    // the split hands out the room once both sides are in: the list takes its remembered width then, and only a width
    // set after that (by your drag) is remembered
    requestAnimationFrame(() => {
      listSide.api.setSize({ size: w });
      window.setTimeout(
        () =>
          listSide.api.onDidDimensionsChange((d) => {
            if (d.width >= 240)
              try {
                localStorage.setItem(LIST_W, String(Math.round(d.width)));
              } catch {
                /* not remembered */
              }
          }),
        300,
      );
    });
  };
  useEffect(() => {
    split.current?.getPanel("list")?.api.setVisible(false); // the list lives in the rail now
  }, [list]); // folded: the tabs take the whole width
  // the page's open chat changed from outside the tabs (a new chat started, a notification followed): it gets a tab.
  // A chat still being sent has a passing name; once the room names it, the tab under the passing name goes.
  const panelThread = (p?: { id: string; params?: unknown } | null) =>
    (p?.params as { thread?: string } | undefined)?.thread || (p?.id.startsWith("chat:") ? p.id.slice(5) : "");
  const findChatPanel = (a: DockviewApi, id: string) =>
    a.getPanel(`chat:${id}`) || a.panels.find((x) => panelThread(x) === id);
  const shownFor = useRef("");
  useEffect(() => {
    if (!api.current) return;
    for (const p of [...api.current.panels]) {
      const t = (p.params as { thread?: string } | undefined)?.thread;
      const settled = t ? data.chats.find((c) => c.id !== t && c.root.cid === t) : undefined;
      if (settled) {
        p.api.updateParameters({ thread: settled.id });
        recent.current = recent.current.map((x) => (x === t ? settled.id : x)).filter((x, i, a) => a.indexOf(x) === i);
        if (current === t) setCurrent(settled.id);
        if (chatNow === t) setChatNow(settled.id);
      } else if (
        t &&
        !data.state.cached &&
        !data.state.more &&
        !data.restoring &&
        !ROOM_ID.test(t) &&
        !data.chats.some((c) => c.id === t || c.root.cid === t)
      ) {
        p.api.close();
      }
    }
    if (!thread || thread === shownFor.current || !data.chats.some((c) => c.id === thread)) return;
    shownFor.current = thread;
    const existing = findChatPanel(api.current, thread);
    if (existing) {
      if (!existing.api.isActive) existing.api.setActive();
      setCurrent(thread);
      setChatNow(thread);
      return;
    }
    openChat(thread);
  });
  // ⌘K (Ctrl+K): the menu. Taken before the usual desk's own ⌘K, which only reached the list's search
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        e.stopPropagation();
        setPalette((on) => !on);
      } else if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "b") {
        e.preventDefault(); // ⌘B (Ctrl+B): the sidebar, shown or hidden
        e.stopPropagation();
        toggleBar.current();
      }
    };
    window.addEventListener("keydown", down, true);
    return () => window.removeEventListener("keydown", down, true);
  }, []); // the chat list beside the tabs: the rail's Messages folds it
  const show = (
    id: string,
    component: keyof typeof KINDS,
    title: string,
    params: object,
    group?: DockviewGroupPanel,
  ) => {
    const a = api.current;
    if (!a) return;
    const have = a.getPanel(id);
    if (have) have.api.setActive();
    else a.addPanel({ id, component, title, params, ...(group ? { position: { referenceGroup: group } } : {}) });
  };
  // beside the chat in use, as the usual desk shows a page: in the pane already next to it, or a new one on its right
  const beside = (from?: DockviewGroupPanel): DockviewGroupPanel | undefined => {
    const a = api.current,
      here = from || a?.activePanel?.group;
    if (!a || !here) return undefined;
    return a.groups.find((g) => g !== here) || a.addGroup({ referenceGroup: here, direction: "right" });
  };
  // A chat opens among the chats: in the pane of the chat you were last in (else any pane that holds a chat), never in
  // the wolt's viewport, where it would start a second viewport beside itself. And the tabs don't pile up: past
  // CHAT_TABS, the chat you have gone longest without looking at gives up its tab (it stays in the list).
  const recent = useRef<string[]>([]);
  const openChat = (id: string) => {
    const c = data.chats.find((x) => x.id === id),
      a = api.current;
    if (!c || !a) return;
    const existing = findChatPanel(a, id);
    if (existing) {
      existing.api.setActive();
      return;
    }
    const open = a.panels.filter((x) => x.id.startsWith("chat:"));
    if (open.length >= CHAT_TABS) {
      const order = (x: string) => {
        const at = recent.current.indexOf(x);
        return at < 0 ? -1 : at;
      };
      const oldest = open
        .filter((x) => x.id !== a.activePanel?.id && panelThread(x) !== chatNow)
        .sort((x, y) => order(panelThread(x)) - order(panelThread(y)))[0];
      oldest?.api.close();
    }
    const home = (findChatPanel(a, chatNow) || a.panels.find((x) => x.id.startsWith("chat:")))?.group;
    show(`chat:${id}`, "chat", chatTitle(c), { thread: id }, home);
  };
  const openWoltChat = (wolt: string, focusChatId?: string) => {
    const a = api.current;
    if (!a || !wolt) return;
    const id = `woltChat:${wolt}`;
    const existing = a.getPanel(id);
    if (existing) {
      existing.api.updateParameters({ woltChat: wolt, focus: focusChatId || "" });
      existing.api.setActive();
      return;
    }
    const home = (
      findChatPanel(a, chatNow) || a.panels.find((x) => x.id.startsWith("chat:") || x.id.startsWith("woltChat:"))
    )?.group;
    show(id, "woltChat", woltName(wolt, data.ctx.wolts), { woltChat: wolt, focus: focusChatId || "" }, home);
  };
  // a chat joined to a session you watch wake (App's watch): it opens on its terminal face, its site beside it, in
  // front of Home or the map; its chat face is one tap away, as on every chat
  const watch = (thread: string) => {
    setOver("");
    setFace(thread, "term");
  };
  // each chat tab shows its chat or its terminal (its face), remembered while the page is open
  const [faces, setFaces] = useState<Record<string, Face>>({});
  const setFace = (thread: string, v: Face) => setFaces((f) => (f[thread] === v ? f : { ...f, [thread]: v }));
  // a chat's terminal, where opener.ts says: framed as its tab's other face when the lodge allows it, else in the browser
  const openTerminal = (thread: string, from: From) => {
    const c = data.chats.find((x) => x.id === thread);
    if (!c || c.group) return;
    const p = placeOf(
      { kind: "terminal", wolt: c.wolt, thread },
      { layout: "dock", from, terminal: dockTerm(data, c) },
    );
    if (p.at === "face") {
      openChat(thread);
      setFace(thread, "term");
    } else if (p.at === "window") window.open(p.url, "_blank", "noopener");
  };
  // each one-wolt chat tab's side, by thread: what to call to make it show "site" or "p:" + a page id
  const chatSides = useRef(new Map<string, (key: string) => void>());
  const side = (thread: string, show: (key: string) => void) => {
    chatSides.current.set(thread, show);
    return () => {
      if (chatSides.current.get(thread) === show) chatSides.current.delete(thread);
    };
  };
  const open = (s: Shown, from: From) => {
    if (s.kind === "terminal") return openTerminal(s.thread, from);
    const c = s.thread ? data.chats.find((x) => x.id === s.thread) : undefined;
    const p = placeOf(s, { layout: "dock", from, oneWolt: !!c && !c.group });
    const there = p.at === "side" ? chatSides.current.get(p.thread) : undefined;
    if (there && p.at === "side") return there(p.key);
    const id = s.kind === "site" ? "site:" + s.wolt : "page:" + s.id; // a side that isn't on screen: the tab, as anywhere else
    const at = api.current?.getPanel(id) || (p.at === "tab" && !p.beside) ? undefined : beside();
    if (s.kind === "site") show(id, "site", s.wolt + " · site", { wolt: s.wolt }, at);
    else show(id, "page", "page", { page: s.id }, at);
  };
  const opens: Opens = { chat: (id) => openChat(id), open };
  const openSite = (wolt: string) => open({ kind: "site", wolt }, "list");
  useEffect(() => {
    bridge.current = { open, watch };
    return () => {
      bridge.current = null;
    };
  }); // what App opens while the dock is up
  const ready = (e: DockviewReadyEvent) => {
    api.current = e.api;
    let restored = false;
    try {
      const saved = JSON.parse(localStorage.getItem(SAVED) || "null");
      if (saved) {
        e.api.fromJSON(saved);
        for (const id of ["home", "wolts", "map"])
          e.api.getPanel(id)?.api.close(); /* the rail's places were tabs once: they are views over the desk now */
        for (const p of [...e.api.panels]) {
          const x = p.params as { thread?: string; woltChat?: string; wolt?: string; page?: string } | undefined;
          if (
            !x?.thread &&
            !x?.woltChat &&
            !x?.wolt &&
            !x?.page &&
            p.id !== "home" &&
            p.id !== "wolts" &&
            p.id !== "map"
          )
            p.api.close();
        } // a tab saved with nothing to show
        restored = e.api.panels.length > 0;
      }
    } catch {
      e.api.clear();
    }
    if (!restored) for (const id of first.length ? first : data.chats.slice(0, 2).map((c) => c.id)) openChat(id);
    e.api.onDidLayoutChange(() => {
      try {
        localStorage.setItem(SAVED, JSON.stringify(e.api.toJSON()));
      } catch {
        /* full or private: the layout just isn't remembered */
      }
    });
    e.api.onDidActivePanelChange((ev) => {
      setSpot(
        ev.panel?.id === "home"
          ? "home"
          : ev.panel?.id === "wolts"
            ? "wolts"
            : ev.panel?.id === "map"
              ? "map"
              : "messages",
      );
      const id = panelThread(ev.panel);
      const wc = (ev.panel?.params as { woltChat?: string } | undefined)?.woltChat || "";
      setCurrent(id);
      setCurrentWolt(wc);
      if (id) {
        recent.current = [...recent.current.filter((x) => x !== id), id].slice(-40);
        setChatNow(id);
        live.current.onActive(id);
      }
    });
    const now = panelThread(e.api.activePanel || e.api.panels.find((x) => x.id.startsWith("chat:"))); // the chat already open when the page loads
    if (now) {
      setCurrent(now);
      setChatNow(now);
    }
    for (const old of e.api.panels.filter((x) => x.id.startsWith("view:"))) old.api.close(); // tabs of the viewport pane that was tried and dropped
  };
  // a wolt picked on the Wolts page: its latest live or writable 1:1 chat, else start fresh
  const toWolt = (w: string) => {
    const dm = pickPreferredWoltChat(w, data.chats, data.state);
    if (dm) openChat(dm.id);
    else data.toWolt(w);
  };
  // a wolt tapped on Home, Wolts or the map: its card (Profile.tsx, the same card the phone shows), and the card leads on
  const [who, setWho] = useState("");
  const card = (w: string) => setWho("w:" + w);
  const openSession = (w: string, name: string) => {
    if (data.openSession) data.openSession(w, name);
    else toWolt(w);
  };
  return (
    <Live.Provider
      value={{
        ...data,
        hello: data.hello,
        toWolt,
        card,
        face: (t) => faces[t] || "chat",
        setFace,
        side,
      }}
    >
      <Open.Provider value={opens}>
        <div
          data-bar={list ? undefined : "hidden"}
          className="lodge-dock relative h-full w-full flex bg-paper text-ink"
        >
          {/* the rail is the desk's own: Home and Wolts open as tabs here, Messages folds the chat list, the last button opens the command menu */}
          <div
            data-rail-zone
            data-pinned={list ? "" : undefined}
            data-resizing={railDrag ? "" : undefined}
            data-letting-go={railDrag && railDrag < RAIL_HIDE ? "" : undefined}
            className="lodge-rail-slot"
            style={{ "--rail-w": `${railW}px` } as CSSProperties}
          >
            {/* the bar's edge drags whether the bar is shown or hidden: pulled out from the strip, it opens */}
            {
              <GentleButton
                type="button"
                aria-label={`Width of the bar: ${railW} pixels. Drag, or use the left and right arrow keys`}
                className="lodge-rail-grip"
                onPointerDown={(e) => {
                  e.currentTarget.setPointerCapture(e.pointerId);
                  railKept.current = railW;
                  setRailDrag(list ? railW : 1);
                }}
                onPointerMove={(e) => {
                  if (!railDrag) return;
                  const left = e.currentTarget.parentElement?.getBoundingClientRect().left || 0;
                  const asked = Math.max(1, e.clientX - left);
                  setRailDrag(asked);
                  if (asked >= RAIL_HIDE) {
                    setRailW(railWidth(asked));
                    if (!list) setList(true);
                  }
                }}
                onPointerUp={() => {
                  if (railDrag && railDrag < RAIL_HIDE) {
                    setList(false);
                    setRailW(railKept.current); // shown again, it is as wide as before this drag
                  } else keepRailW(railW);
                  setRailDrag(0);
                }}
                onPointerCancel={() => setRailDrag(0)}
                onDoubleClick={() => {
                  keepRailW(RAIL_DEFAULT);
                  setList(true);
                }}
                onKeyDown={(e) => {
                  if (!list) {
                    if (e.key === "ArrowRight") setList(true);
                  } else if (e.key === "ArrowLeft") keepRailW(railW - 16);
                  else if (e.key === "ArrowRight") keepRailW(railW + 16);
                }}
              />
            }
            <Rail
              at={over || "messages"}
              waiting={data.chats.filter(waits).length}
              onHome={() => setOver("home")}
              onMessages={() => {
                if (over) setOver("");
                else setList(!list);
              }}
              onWolts={() => setOver("wolts")}
              onMap={() => setOver("map")}
              onApps={apps}
              onWolves={wolves}
              onSettings={settings}
              onShell={shell}
              pinned={list}
              list={
                <DeskList
                  state={data.state}
                  ctx={data.ctx}
                  chats={data.chats}
                  current={current}
                  currentWolt={currentWolt}
                  onOpen={away(openChat)}
                  onOpenWoltChat={away(openWoltChat)}
                  onOpenSession={(w, name) => {
                    setHomeOn(false);
                    openSession(w, name);
                  }}
                  onNew={newChat}
                  onWolt={openSite}
                  onHello={data.hello}
                  helloCompact
                  noSearch
                  onSearch={() => setPalette(true)}
                  fill
                />
              }
            />
          </div>
          {/* one button, always in the same place: over the bar's corner while it is shown, at the page's corner once it is hidden */}
          <span className="lodge-bar-show">
            <IconButton
              size="sm"
              press="none"
              label={list ? "Hide sidebar (⌘B)" : "Show sidebar (⌘B)"}
              icon={<PanelLeft size={16} aria-hidden />}
              onClick={() => setList(!list)}
            />
          </span>
          {overlays}
          {who && (
            <Profile
              who={who as `w:${string}`}
              state={data.state}
              person={(e) => data.ctx.person(e)}
              msgs={data.ctx.all}
              onPick={setWho}
              onClose={() => setWho("")}
              onSession={(w, name) => {
                setWho("");
                setHomeOn(false);
                openSession(w, name);
              }}
              onMessage={(w) => {
                setWho("");
                setHomeOn(false);
                toWolt(w);
              }}
              onNewChat={(w) => {
                setWho("");
                setHomeOn(false);
                (data.newWith || data.toWolt)(w);
              }}
              onOpen={(t) => {
                setWho("");
                setHomeOn(false);
                openChat(t);
              }}
            />
          )}
          <Palette
            open={palette}
            onOpen={(on) => {
              if (on) setHomeOn(false);
              setPalette(on);
            }}
            api={api.current}
            to={opens}
            openChat={openChat}
            toggleList={() => setList((on) => !on)}
            newChat={newChat}
            push={push}
            reset={reset}
          />
          <Slots.Provider
            value={{
              list: (
                <DeskList
                  state={data.state}
                  ctx={data.ctx}
                  chats={data.chats}
                  current={current}
                  currentWolt={currentWolt}
                  onCollapse={() => setList(false)}
                  onOpen={openChat}
                  onOpenWoltChat={openWoltChat}
                  onOpenSession={(w, name) => {
                    setHomeOn(false);
                    openSession(w, name);
                  }}
                  onNew={newChat}
                  onWolt={openSite}
                  onHello={data.hello}
                  helloCompact
                  noSearch
                  fill
                />
              ),
              tabs: (
                <div className="flex-1 min-w-0 min-h-0">
                  <DockviewReact components={KINDS} defaultTabComponent={TabLabel} onReady={ready} theme={themeLight} />
                </div>
              ),
            }}
          >
            <div className="relative flex-1 min-w-0 min-h-0">
              <SplitviewReact
                components={SIDES}
                onReady={sides}
                orientation={Orientation.HORIZONTAL}
                proportionalLayout={false}
                className="dockview-theme-light"
              />
              {over && (
                <Open.Provider value={{ ...opens, chat: away(opens.chat), open: away(opens.open) }}>
                  <div key={over} className="absolute inset-0 z-[5] bg-paper animate-[fadein_.15s_ease-out]">
                    {over === "home" ? <HomeTab /> : over === "wolts" ? <WoltsTab /> : <MapTab />}
                  </div>
                </Open.Provider>
              )}
            </div>
          </Slots.Provider>
        </div>
      </Open.Provider>
    </Live.Provider>
  );
}
