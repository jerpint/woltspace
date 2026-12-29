// A lodge phone on a wide screen: the lodge's dark rail down the left, and a home to land on when no chat is open.
// The same panes as on a phone (chats, a chat, a page), only more of them side by side.
import { NewWoltButton } from "./NewWolt";
import { LodgeTeamsBody } from "./LodgeTeams";
import { Switch } from "./ui/Switch";
import { Face } from "./ui/Face";
import { Button, IconButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import {
  AlarmClock,
  ChevronLeft,
  ExternalLink,
  RotateCw,
  Hammer,
  Menu as MenuIcon,
  List,
  MessageCircle,
  PanelLeftClose,
  PanelRightClose,
  PanelRightOpen,
  PawPrint,
  Search,
  Settings,
  SquarePen,
  SquareTerminal,
  X,
  Map as MapIcon,
} from "lucide-react";
import { woltColor, woltFace, type Ctx, voiceInk } from "./Message";
import { LookButton } from "./LookButton";
import { ThemeButton } from "./ThemeButton";
import { GentleButton } from "./GentleButton";
import { mood } from "./WoltStrip";
import { threadTitle } from "./Threads";
import type { ReactNode } from "react";
import { woltName } from "./room";
import type { PageOrigin, State } from "./room";
import { parsePageQuoteMessage } from "./SessionStream";
import { preview, type Chat } from "./Home";
import { LodgeScene } from "./LodgeScene";
import { Welcome, starterWolt } from "./Welcome";
import { LodgeMap } from "./LodgeMap";
import { QUOTES } from "./lodgeArt";
import { useEffect, useRef, useState } from "react";
import { goOf, linkOf, sayOf, sealedSite } from "./pages";
import { LinkAsk } from "./Page";
import { SealedFrame } from "./Sealed";
import { SessionsList } from "./SessionsList";
import { InstallSuggestion } from "./InstallSuggestion";

export type Spot = "home" | "messages" | "wolts" | "map";

export function Rail({
  at,
  waiting,
  onHome,
  onMessages,
  onWolts,
  onMap,
  onApps,
  onWolves,
  onMenu,
  onSettings,
  onShell,
  list,
  pinned,
}: {
  at: Spot;
  waiting: number;
  onHome: () => void;
  onMessages: () => void;
  onWolts: () => void;
  onMap?: () => void;
  onApps: () => void;
  onWolves?: () => void; // a lodge phone: the wolves sheet, left out for a shared room, which has none
  onMenu?: () => void; // a menu of its own, where the page has one. The desk has none: what it would open is the search box (⌘K)
  onSettings?: () => void; // a lodge phone: the lodge's own settings, in a sheet
  onShell?: () => void; // a lodge phone: a shell on the lodge's machine, over the page
  list?: ReactNode; // the chat list: narrow, the bar shows its faces; wide, all of it
  pinned?: boolean; // shown, beside the page; else the bar is put away and takes no room
}) {
  const here = (on: boolean) => (on ? ("page" as const) : undefined);
  const places: { key: string; label: string; title: string; icon: ReactNode; on: boolean; go: () => void }[] = [
    {
      key: "messages",
      label: waiting ? `Messages: ${waiting} waiting on you` : "Messages",
      title: "Messages",
      icon: <MessageCircle size={18} />,
      on: at === "messages",
      go: onMessages,
    },
    {
      key: "wolts",
      label: "Wolts",
      title: "Your wolts",
      icon: <PawPrint size={18} />,
      on: at === "wolts",
      go: onWolts,
    },
    ...(onMap
      ? [
          {
            key: "map",
            label: "The lodge map",
            title: "The lodge map",
            icon: <MapIcon size={18} />,
            on: at === "map",
            go: onMap,
          },
        ]
      : []),
    { key: "apps", label: "Apps", title: "Apps", icon: <Hammer size={17} />, on: false, go: onApps },
    ...(onWolves
      ? [{ key: "wolves", label: "Wolves", title: "Wolves", icon: <AlarmClock size={17} />, on: false, go: onWolves }]
      : []),
    ...(onSettings
      ? [
          {
            key: "settings",
            label: "Lodge settings",
            title: "Lodge settings",
            icon: <Settings size={17} />,
            on: false,
            go: onSettings,
          },
        ]
      : []),
    ...(onShell
      ? [
          {
            key: "shell",
            label: "Terminal",
            title: "Terminal",
            icon: <SquareTerminal size={17} />,
            on: false,
            go: onShell,
          },
        ]
      : []),
  ];
  return (
    <>
      {/* hidden, the bar leaves its places as a column of icons under its button: one click to each, no list */}
      <nav aria-label="Lodge places" inert={pinned} className="lodge-bar-strip">
        <GentleButton
          type="button"
          aria-label="Home"
          title="Home"
          aria-current={here(at === "home")}
          onClick={onHome}
          className={`flex-none w-7 h-7 p-0 mb-1 rounded-full border-0 bg-transparent cursor-pointer ${at === "home" ? "ring-2 ring-acc" : "hover:ring-2 hover:ring-rail-on"}`}
        >
          <img src="/room-icon.png" alt="" className="w-full h-full rounded-full" />
        </GentleButton>
        {places.map((x) => (
          <span key={x.key} className="relative">
            <IconButton
              size="sm"
              press="none"
              label={x.label}
              tone={x.on ? "outline" : "plain"}
              icon={x.icon}
              onClick={x.go}
            />
            {x.key === "messages" && waiting > 0 && (
              <span className="absolute -top-0.5 -right-0.5 min-w-4 h-4 px-1 rounded-full bg-acc text-white font-mono font-semibold text-tag leading-4 text-center pointer-events-none">
                {waiting}
              </span>
            )}
          </span>
        ))}
        <span className="flex-1" />
        {onMenu && (
          <IconButton size="sm" press="none" label="Menu and settings" icon={<MenuIcon size={17} />} onClick={onMenu} />
        )}
      </nav>
      <nav
        aria-label="Lodge"
        data-pinned={pinned ? "" : undefined}
        inert={!pinned}
        className="lodge-rail bg-rail text-rail-ink"
      >
        <div className="lodge-rail-in rail-dark relative h-full flex flex-col">
          <div className="flex-none flex items-center gap-0.5 h-10 pl-11 pr-2">
            <GentleButton
              type="button"
              data-rail-home
              aria-label="Home"
              title="Home"
              aria-current={here(at === "home")}
              onClick={onHome}
              className={`flex-none w-7 h-7 p-0 mr-2 rounded-full border-0 bg-transparent cursor-pointer ${at === "home" ? "ring-2 ring-acc" : "hover:ring-2 hover:ring-rail-on"}`}
            >
              <img src="/room-icon.png" alt="" className="w-full h-full rounded-full" />
            </GentleButton>
            <span className="rail-wide flex-1 min-w-0 flex items-center gap-0.5">
              <span className="min-w-0 flex items-center gap-0.5 overflow-hidden">
                {places.map((x) => (
                  <IconButton
                    key={x.key}
                    size="sm"
                    press="none"
                    label={x.title}
                    tone={x.on ? "outline" : "plain"}
                    icon={x.icon}
                    onClick={x.go}
                  />
                ))}
              </span>
              <span className="flex-1" />
              {onMenu && (
                <IconButton
                  size="sm"
                  press="none"
                  label="Menu and settings"
                  icon={<MenuIcon size={17} />}
                  onClick={onMenu}
                />
              )}
            </span>
          </div>
          <div data-rail-list className="flex-1 min-h-0 flex flex-col">
            {list}
          </div>
        </div>
      </nav>
    </>
  );
}

const ago = (t: number) => {
  const d = Date.now() / 1000 - t;
  return d < 60
    ? "now"
    : d < 3600
      ? `${Math.floor(d / 60)}m`
      : d < 86400
        ? `${Math.floor(d / 3600)}h`
        : new Date(t * 1000).toLocaleDateString(undefined, { weekday: "short" });
};
export const waits = (c: Chat) => c.fresh && c.last.kind === "wolt";
// a chat's title, the one over its conversation: the name it was given, or else how it began
export const titled = (c: Chat) => threadTitle(c.root);
const who = (c: Chat) => (c.group ? c.group.join(", ") : c.wolt);
// who is in a group, each name in that wolt's own colour, and "+N" for the ones that don't fit
export function Members({
  names,
  ctx,
  most = 2,
  plain,
}: {
  names: string[];
  ctx: Ctx;
  most?: number;
  plain?: boolean;
}) {
  return (
    <>
      {names.slice(0, most).map((w, i) => (
        <span key={w}>
          {i > 0 && <span className="text-dim font-normal">, </span>}
          <span style={plain ? undefined : { color: voiceInk(woltColor(w, ctx.wolts)) }}>{w}</span>
        </span>
      ))}
      {names.length > most && <span className="text-dim font-normal"> +{names.length - most}</span>}
    </>
  );
}

// The order of the chats on a wide screen, and so of Alt+1…9: what waits on you first, then the rest, each newest first.
export const deskOrder = (chats: Chat[]) => [...chats.filter(waits), ...chats.filter((c) => !waits(c))];

// Messages on a wide screen: search and New chat on top, then one list of chats. Hold Alt to see each chat's number.
// With a chat open the list can be collapsed (its button); Messages on the rail, or ⌘K, brings it back beside the chat.
type DeskListProps = {
  state: State;
  ctx: Ctx;
  chats: Chat[];
  current: string;
  onCollapse?: () => void;
  onOpen: (id: string) => void;
  onOpenSession?: (wolt: string, sessionName: string) => void;
  onNew: () => void;
  onWolt: (wolt: string) => void;
  onHello?: (wolt: string) => Promise<unknown>; // a new lodge: the empty list greets you with the starter wolt
  helloCompact?: boolean;
  noSearch?: boolean;
  onSearch?: () => void;
  tiles?: boolean;
  fill?: boolean;
};

export function DeskList(props: DeskListProps) {
  if (props.state.lodge) {
    return (
      <SessionsList
        state={props.state}
        ctx={props.ctx}
        chats={props.chats}
        current={props.current}
        onOpenChat={props.onOpen}
        onOpenSession={props.onOpenSession}
        onStartWolt={props.onWolt}
        onHello={props.onHello}
        helloCompact={props.helloCompact}
        onNew={props.onNew}
        onCollapse={props.onCollapse}
        fill={props.fill}
        noSearch={props.noSearch}
        onSearch={props.onSearch}
        tiles={props.tiles}
        footer={<InstallSuggestion />}
      />
    );
  }
  return <LegacyDeskList {...props} />;
}

function LegacyDeskList({
  state,
  ctx,
  chats,
  current,
  onCollapse,
  onOpen,
  onNew,
  onWolt,
  noSearch,
  fill,
}: DeskListProps) {
  // fill: as wide as what holds it (the dock's split sets the width). noSearch: the dock has a menu for finding things (⌘K), so the list is only the list
  const [q, setQ] = useState(""),
    [alt, setAlt] = useState(false);
  useEffect(() => {
    const key = (e: KeyboardEvent) => setAlt(e.altKey),
      off = () => setAlt(false);
    window.addEventListener("keydown", key);
    window.addEventListener("keyup", key);
    window.addEventListener("blur", off);
    return () => {
      window.removeEventListener("keydown", key);
      window.removeEventListener("keyup", key);
      window.removeEventListener("blur", off);
    };
  }, []);
  const list = deskOrder(chats),
    find = q.trim().toLowerCase();
  const name = (c: Chat) => (c.group ? c.group.join(", ") : c.wolt);
  const shown = find
    ? list.filter(
        (c) =>
          name(c).toLowerCase().includes(find) ||
          titled(c).toLowerCase().includes(find) ||
          preview(c.last).toLowerCase().includes(find),
      )
    : list;
  const strangers = find
    ? state.members.wolts.filter(
        (w) => !w.paused && w.wolt.toLowerCase().includes(find) && !chats.some((c) => c.wolt === w.wolt),
      )
    : [];
  return (
    <aside
      aria-label="Messages"
      className={`${fill ? "flex-1 min-w-0" : "flex-none w-[320px]"} h-full flex flex-col border-r border-line bg-paper`}
    >
      <div className="flex-none px-3 pt-2.5 pb-2.5 border-b border-line">
        <div className={`flex items-center gap-1.5 ${noSearch ? "" : "mb-2"}`}>
          <h2 className="flex-1 m-0 pl-0.5 font-mono font-semibold text-reading text-ink">Messages</h2>
          <button
            type="button"
            aria-label="New chat"
            title="New chat"
            onClick={onNew}
            className="flex-none w-8 h-8 grid place-items-center rounded-field border border-line bg-panel text-ink cursor-pointer hover:border-acc hover:text-acc transition-colors"
          >
            <SquarePen size={17} />
          </button>
          {onCollapse && (
            <button
              type="button"
              aria-label="Collapse the list"
              title="Collapse the list"
              onClick={onCollapse}
              className="flex-none w-8 h-8 grid place-items-center rounded-field border border-line bg-panel text-dim cursor-pointer hover:border-acc hover:text-acc transition-colors"
            >
              <PanelLeftClose size={17} />
            </button>
          )}
        </div>
        {!noSearch && (
          <div className="flex">
            <label className="flex-1 min-w-0 flex items-center gap-2 h-9 px-2.5 rounded-field bg-panel border border-line focus-within:border-acc">
              <Search size={15} className="text-dim flex-none" />
              <input
                data-chat-search
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search"
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    setQ("");
                    e.currentTarget.blur();
                  }
                  if (e.key === "Enter" && shown[0]) {
                    onOpen(shown[0].id);
                    setQ("");
                    e.currentTarget.blur();
                  }
                }}
                className="flex-1 min-w-0 border-0 outline-0 bg-transparent text-body"
              />
              {q ? (
                <button
                  type="button"
                  aria-label="Clear"
                  onClick={() => setQ("")}
                  className="border-0 bg-transparent p-0 text-dim cursor-pointer"
                >
                  <X size={15} />
                </button>
              ) : (
                <kbd className="flex-none font-mono text-tag text-dim border border-line rounded px-1">⌘K</kbd>
              )}
            </label>
          </div>
        )}
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain py-1">
        {shown.map((c) => {
          const n = list.indexOf(c) + 1,
            busy = !c.group && !!state.working?.[c.wolt],
            wait = waits(c);
          return (
            <button
              key={c.id}
              type="button"
              onClick={() => onOpen(c.id)}
              aria-current={c.id === current ? "true" : undefined}
              className={`w-[calc(100%-12px)] mx-1.5 flex items-center gap-2.5 px-2 py-1.5 rounded-field border-0 text-left cursor-pointer transition-colors ${c.id === current ? "bg-acc-tab" : "bg-transparent hover:bg-wash"}`}
            >
              <span className="relative flex-none w-8 h-8">
                {c.group ? (
                  c.group
                    .slice(0, 2)
                    .map((w, i) => (
                      <img
                        key={w}
                        src={woltFace(w)}
                        alt=""
                        className={`pixel absolute top-1/2 -translate-y-1/2 w-5 h-5 rounded-full bg-paper ring-2 ring-paper ${i ? "left-3" : "left-0 z-[1]"}`}
                      />
                    ))
                ) : (
                  <img src={woltFace(c.wolt)} alt="" className="pixel w-8 h-8" />
                )}
                {(busy || wait) && (
                  <i
                    title={wait ? "waiting on you" : "working"}
                    className={`absolute -right-0.5 -bottom-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-paper ${wait ? "bg-waiting" : "bg-working"}`}
                  />
                )}
              </span>
              <span className="flex-1 min-w-0">
                <span className="flex items-baseline gap-2">
                  <b
                    className={`flex-none max-w-[70%] truncate font-mono text-ui ${c.fresh ? "" : "font-semibold"}`}
                    style={c.group ? undefined : { color: voiceInk(woltColor(c.wolt, ctx.wolts)) }}
                  >
                    {c.group ? <Members names={c.group} ctx={ctx} /> : woltName(c.wolt, ctx.wolts)}
                  </b>
                  {c.tag && <span className="flex-none font-mono text-meta text-dim">{c.tag}</span>}
                  {titled(c) && <span className="min-w-0 truncate text-small text-dim">{titled(c)}</span>}
                  <small className="ml-auto flex-none font-mono text-label text-dim">
                    {alt && n <= 9 ? (
                      <kbd className="px-1 rounded border border-acc text-acc">{n}</kbd>
                    ) : (
                      ago(c.last.at)
                    )}
                  </small>
                </span>
                <span
                  className={`block truncate text-note leading-snug ${c.fresh ? "text-ink font-medium" : "text-dim"}`}
                >
                  {c.last.kind === "human" ? "You: " : c.group && c.last.kind === "wolt" ? c.last.wolt + ": " : ""}
                  {preview(c.last).slice(0, 160)}
                </span>
              </span>
            </button>
          );
        })}
        {strangers.map((w) => (
          <button
            key={w.wolt}
            type="button"
            onClick={() => {
              setQ("");
              onWolt(w.wolt);
            }}
            className="w-[calc(100%-12px)] mx-1.5 flex items-center gap-2.5 px-2 py-1.5 rounded-field border-0 bg-transparent hover:bg-wash text-left cursor-pointer"
          >
            <img src={woltFace(w.wolt, w.creature)} alt="" className="pixel flex-none w-8 h-8" />
            <span className="flex-1 min-w-0">
              <b className="block truncate font-mono text-ui" style={{ color: voiceInk(woltColor(w.wolt, ctx.wolts)) }}>
                {w.display_name || w.wolt}
              </b>
              <span className="block text-note text-dim">Start a chat</span>
            </span>
          </button>
        ))}
        {!shown.length && !strangers.length && (
          <p className="text-center text-dim font-mono text-xs mt-6 px-6">
            {find ? `Nothing for “${q.trim()}”` : "No chats yet. Start one with the pencil."}
          </p>
        )}
      </div>
      <InstallSuggestion />
    </aside>
  );
}

// The chats on your desk right now, as tabs over the open one: a face, a name, a dot for working or waiting on you.
// The list beside it stays the whole inbox; a chat you open joins the tabs, × (or a middle click) takes it off.
export function ChatTabs({
  tabs,
  current,
  state,
  ctx,
  onOpen,
  onClose,
}: {
  tabs: Chat[];
  current: string;
  state: State;
  ctx: Ctx;
  onOpen: (id: string) => void;
  onClose: (id: string) => void;
}) {
  return (
    <div
      role="tablist"
      aria-label="Open chats"
      className="flex-none flex items-end h-9 px-2 overflow-x-auto overflow-y-hidden [scrollbar-width:none] bg-chrome border-b border-line-strong shadow-[inset_0_-1px_0_#18100a0a]"
    >
      {tabs.map((c, i) => {
        const on = c.id === current,
          busy = !c.group && !!state.working?.[c.wolt],
          wait = waits(c),
          afterOn = i > 0 && tabs[i - 1].id === current;
        return (
          <div
            key={c.id}
            role="tab"
            aria-selected={on}
            tabIndex={0}
            title={c.group ? c.group.join(", ") : woltName(c.wolt, ctx.wolts)}
            onClick={() => onOpen(c.id)}
            onAuxClick={(e) => {
              if (e.button === 1) {
                e.preventDefault();
                onClose(c.id);
              }
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onOpen(c.id);
              }
            }}
            className={`group relative flex-[0_1_180px] min-w-[92px] h-[30px] flex items-center gap-2 pl-2.5 pr-1.5 cursor-pointer select-none transition-colors ${
              on
                ? "bg-paper rounded-t-control border border-b-0 border-line-strong -mb-px h-[31px] shadow-[inset_0_2px_0_var(--color-acc)]"
                : `hover:bg-paper-hover rounded-t-control ${i > 0 && !afterOn ? "before:absolute before:left-0 before:top-2 before:bottom-2 before:w-px before:bg-line-faint" : ""}`
            }`}
          >
            <span className="relative flex-none w-[18px] h-[18px]">
              <img
                src={woltFace(c.group ? c.group[0] : c.wolt)}
                alt=""
                className={`pixel w-[18px] h-[18px] ${on ? "" : "opacity-80"}`}
              />
              {(busy || wait) && (
                <i
                  className={`absolute -right-1 -bottom-1 w-2 h-2 rounded-full ring-2 ${on ? "ring-paper" : "ring-chrome"} ${wait ? "bg-waiting" : "bg-working"}`}
                />
              )}
            </span>
            <span
              className={`min-w-0 flex-1 truncate font-mono text-small ${on ? "font-semibold" : c.fresh ? "font-semibold text-ink" : "text-ink-soft"}`}
              style={on && !c.group ? { color: voiceInk(woltColor(c.wolt, ctx.wolts)) } : undefined}
            >
              {c.group ? <Members names={c.group} ctx={ctx} plain={!on} /> : woltName(c.wolt, ctx.wolts)}
              {titled(c) && <span className="font-normal text-dim"> · {titled(c)}</span>}
            </span>
            <button
              type="button"
              aria-label="Close this tab"
              title="Close tab"
              onClick={(e) => {
                e.stopPropagation();
                onClose(c.id);
              }}
              className={`flex-none w-5 h-5 grid place-items-center rounded-md border-0 bg-transparent text-dim cursor-pointer hover:bg-wash-strong hover:text-ink ${on ? "" : "opacity-0 group-hover:opacity-100 focus:opacity-100"}`}
            >
              <X size={13} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

// The tray beside a chat: what that wolt has to show you, one tab each. Its site, then the pages it sent in this chat.
export type TrayItem = { key: string; label: string };
// Its controls are its own: one button tucks the tray to the edge (and Alt+\ does too), and with more tabs than fit, a
// menu lists them all, to pick one or to take one off the tray.
export function TrayTabs({
  items,
  at,
  wolt,
  site,
  sheet,
  onPick,
  onMin,
  onDrop,
}: {
  items: TrayItem[];
  at: string;
  wolt: string;
  site?: boolean;
  sheet?: boolean;
  onPick: (key: string) => void;
  onMin: () => void;
  onDrop: (key: string) => void;
}) {
  const [menu, setMenu] = useState(false),
    box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // the menu closes on a click anywhere else, or Escape
    if (!menu) return;
    const out = (e: MouseEvent) => {
        if (!box.current?.contains(e.target as Node)) setMenu(false);
      },
      key = (e: KeyboardEvent) => {
        if (e.key === "Escape") setMenu(false);
      };
    addEventListener("mousedown", out);
    addEventListener("keydown", key);
    return () => {
      removeEventListener("mousedown", out);
      removeEventListener("keydown", key);
    };
  }, [menu]);
  const ctl =
    "flex-none w-7 h-7 grid place-items-center rounded-md border-0 bg-transparent text-dim cursor-pointer hover:bg-wash-strong hover:text-ink";
  return (
    <div
      role="tablist"
      aria-label={wolt ? `What ${wolt} shows you` : "Beside the chat"}
      className={`relative flex-none flex items-center gap-1 ${sheet ? "h-11 pl-0.5" : "h-9 pl-2"} pr-1 bg-chrome border-b border-line-strong`}
    >
      {sheet && (
        <button
          type="button"
          aria-label="Back to the chat"
          onClick={onMin}
          className="flex-none w-9 h-10 grid place-items-center border-0 bg-transparent text-acc cursor-pointer"
        >
          <ChevronLeft size={24} />
        </button>
      )}
      {wolt &&
        (site ? (
          <button
            type="button"
            role="tab"
            aria-selected={at === "site"}
            title={`${wolt}'s site`}
            onClick={() => onPick("site")}
            className={`flex-none inline-flex items-center gap-1.5 h-7 pl-1 pr-2 mr-0.5 rounded-md border-0 font-mono text-small cursor-pointer transition-colors ${at === "site" ? "bg-paper text-ink font-semibold shadow-hairline" : "bg-transparent text-ink-soft font-semibold hover:bg-paper-hover"}`}
          >
            <Face src={woltFace(wolt)} size="xs" />
            Site
          </button>
        ) : (
          <Face src={woltFace(wolt)} size="xs" className="mx-1" />
        ))}
      <div className="min-w-0 flex-1 flex items-center gap-1 overflow-x-auto [scrollbar-width:none]">
        {/* a page's tab closes with its own ×, like any tab (the wolt's site is not yours to close) */}
        {items
          .filter((t) => t.key !== "site")
          .map((t) => (
            <span
              key={t.key}
              className={`group flex-none max-w-[190px] inline-flex items-center h-7 rounded-md transition-colors ${t.key === at ? "bg-paper shadow-hairline" : "hover:bg-paper-hover"}`}
            >
              <button
                type="button"
                role="tab"
                aria-selected={t.key === at}
                title={t.label}
                onClick={() => onPick(t.key)}
                className={`min-w-0 truncate h-7 pl-2.5 ${t.key.startsWith("p:") ? "pr-1" : "pr-2.5"} border-0 bg-transparent font-mono text-small cursor-pointer ${t.key === at ? "text-ink font-semibold" : "text-ink-soft"}`}
              >
                {t.label}
              </button>
              {t.key.startsWith("p:") && (
                <button
                  type="button"
                  aria-label={`Close ${t.label}`}
                  title="Close"
                  onClick={() => onDrop(t.key)}
                  className={`flex-none w-5 h-5 mr-1 grid place-items-center rounded border-0 bg-transparent text-dim cursor-pointer hover:bg-wash-strong hover:text-ink ${t.key === at ? "" : "opacity-0 group-hover:opacity-100 focus:opacity-100"}`}
                >
                  <X size={12} />
                </button>
              )}
            </span>
          ))}
      </div>
      {items.length > 1 && (
        <button
          type="button"
          aria-label="All the tray's tabs"
          aria-expanded={menu}
          title="All tabs"
          onClick={() => setMenu(!menu)}
          className={`${ctl} ${menu ? "bg-wash-strong text-ink" : ""}`}
        >
          <List size={15} />
        </button>
      )}
      {!sheet && (
        <button
          type="button"
          aria-label="Tuck the tray away"
          title="Tuck away (Alt+\\)"
          onClick={onMin}
          className={ctl}
        >
          <PanelRightClose size={16} />
        </button>
      )}
      {menu && (
        <>
          <div
            ref={box}
            role="menu"
            className="absolute right-1.5 top-[38px] z-[41] w-[280px] max-h-[60vh] overflow-y-auto py-1 rounded-field border border-line bg-panel shadow-menu"
          >
            {items.map((t) => (
              <div
                key={t.key}
                className={`flex items-center gap-1 mx-1 pl-2.5 pr-1 rounded-md ${t.key === at ? "bg-acc-tab" : "hover:bg-wash"}`}
              >
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setMenu(false);
                    onPick(t.key);
                  }}
                  className={`min-w-0 flex-1 py-1.5 border-0 bg-transparent text-left truncate font-mono text-note cursor-pointer ${t.key === at ? "font-semibold text-ink" : "text-ink-soft"}`}
                >
                  {t.label}
                </button>
                {t.key.startsWith("p:") && (
                  <button
                    type="button"
                    aria-label={`Take ${t.label} off the tray`}
                    title="Take off the tray"
                    onClick={() => onDrop(t.key)}
                    className={ctl}
                  >
                    <X size={13} />
                  </button>
                )}
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}

// The tray tucked away: a slim strip at the edge with the one button that brings it back.
export function TrayRail({ wolt, onOpen }: { wolt: string; onOpen: () => void }) {
  return (
    <div className="flex-none w-9 h-full flex flex-col items-center gap-2 pt-1 border-l border-line-deep bg-chrome">
      <button
        type="button"
        aria-label="Open the tray"
        title={`What ${wolt || "this wolt"} shows you (Alt+\\)`}
        onClick={onOpen}
        className="w-7 h-7 grid place-items-center rounded-md border-0 bg-transparent text-dim cursor-pointer hover:bg-paper-glass-strong hover:text-ink"
      >
        <PanelRightOpen size={16} />
      </button>
      {wolt && <Face src={woltFace(wolt)} size="xs" className="opacity-70" />}
    </div>
  );
}

// Words a wolt's site offers you to send (a button with data-say="the words"): shown here first, and sent into the
// chat as your message only when you tap Send. A page can never say anything for you by itself.
export function SayAsk({
  wolt,
  words,
  send,
  close,
}: {
  wolt: string;
  words: string;
  send: (text: string) => void;
  close: () => void;
}) {
  return (
    <Dialog
      label="Send this?"
      onClose={close}
      layer="viewer"
      className="w-full max-w-[480px] m-2 mb-[max(8px,env(safe-area-inset-bottom))]"
    >
      <div className="text-ui text-dim">Send to {wolt}, as your message</div>
      <div className="mt-1 text-lead font-semibold whitespace-pre-wrap break-words max-h-[40vh] overflow-auto">
        {words}
      </div>
      <div className="flex gap-2 mt-3.5">
        <Button press="none" size="lg" onClick={close} className="flex-1">
          Cancel
        </Button>
        <Button
          press="none"
          size="lg"
          tone="main"
          onClick={() => {
            close();
            send(words);
          }}
          className="flex-1"
        >
          Send
        </Button>
      </div>
    </Dialog>
  );
}

// A wolt's site in the tray, as it is: the real pages, live from the host's own lodge, with their styles, scripts and
// anything else they load, reloading as the wolt edits them. Trusted, as the lodge itself shows a wolt's site: what
// runs there runs as the host does on their lodge. It keeps its own login there and can't take this page anywhere.
// answer: where words the site offers to send go (SayAsk); the site asks with parent.postMessage({ shellphone: 1, type: "say", text }).
export function TrustedSite({
  base,
  wolt,
  answer,
  onQuote,
}: {
  base: string;
  wolt: string;
  answer?: (text: string) => void;
  onQuote?: (origin: PageOrigin) => void;
}) {
  const [n, setN] = useState(0),
    [say, setSay] = useState("");
  const frame = useRef<HTMLIFrameElement>(null);
  const url = `${base}/wolt/${encodeURIComponent(wolt)}/site/`;
  useEffect(() => {
    if (!answer && !onQuote) return;
    let frameOrigin = location.origin;
    try {
      if (base) frameOrigin = new URL(base, location.origin).origin;
    } catch {
      frameOrigin = location.origin;
    }
    const hear = (e: MessageEvent) => {
      if (!frame.current || e.source !== frame.current.contentWindow || e.data?.shellphone !== 1) return;
      if (e.origin !== location.origin && e.origin !== frameOrigin) return;
      if (onQuote) {
        const q = parsePageQuoteMessage(e.data, wolt);
        if (q) {
          frame.current.contentWindow?.postMessage(
            { shellphone: 1, type: "page-quote-ack", ...(q.id !== undefined ? { id: q.id } : {}) },
            e.origin,
          );
          onQuote({ page: q.page, quote: q.quote });
          return;
        }
      }
      if (answer) {
        const words = sayOf(e.data);
        if (words) setSay(words);
      }
    }; // only this site's frame
    addEventListener("message", hear);
    return () => removeEventListener("message", hear);
  }, [answer, onQuote, base, wolt]);
  const b =
    "flex-none h-7 px-2 inline-flex items-center gap-1 rounded-md border-0 bg-transparent font-mono text-caption text-dim cursor-pointer no-underline hover:bg-wash-strong hover:text-ink";
  return (
    <div className="absolute inset-0 flex flex-col bg-paper">
      <div data-site-bar className="flex-none flex items-center gap-1 h-9 pl-3 pr-1.5 border-b border-line bg-panel">
        <span className="min-w-0 flex-1 truncate font-mono text-caption text-dim">
          {wolt}'s site · live from your lodge
        </span>
        <button
          type="button"
          onClick={() => setN(n + 1)}
          className={b}
          title="Back to the site's front page, loaded again"
        >
          <RotateCw size={13} />
          reload
        </button>
        <a href={url} target="_blank" rel="noopener noreferrer" className={b} title="In a tab of its own">
          <ExternalLink size={13} />
          new tab
        </a>
      </div>
      <iframe
        ref={frame}
        key={n}
        src={url}
        title={`${wolt}'s site`}
        sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-downloads"
        referrerPolicy="no-referrer"
        className="min-h-0 flex-1 w-full border-0 bg-white"
      />
      <div
        data-seal-note
        className="flex-none px-4 py-1.5 border-t border-line text-center font-mono text-label text-dim"
      >
        Your own wolt's site, shown as your lodge shows it. Blank? Open it in a new tab once, to sign in to your lodge
        there.
      </div>
      {say && answer && <SayAsk wolt={wolt} words={say} send={answer} close={() => setSay("")} />}
    </div>
  );
}

// A wolt's site in the tray: one page of it at a time, fetched by the phone's server from the lodge and drawn sealed, like
// any page a wolt sends. It keeps itself fresh while it is on screen, a link to another page of the same site opens that page here,
// and the whole site, with everything a sealed page can't load, is one tap away in a tab of its own. A button with
// data-say offers words to send (SayAsk).
export function SiteView({ wolt, full, answer }: { wolt: string; full?: string; answer?: (text: string) => void }) {
  const [page, setPage] = useState("index.html"),
    [html, setHtml] = useState<string | null>(null),
    [gone, setGone] = useState(false),
    [ask, setAsk] = useState(""),
    [say, setSay] = useState("");
  const frame = useRef<HTMLIFrameElement>(null),
    have = useRef<string | null>(null);
  useEffect(() => {
    // one look at a time, and none left over from the page before: an answer that comes late can't redraw what was replaced
    const end = new AbortController();
    let busy = false;
    const load = () => {
      if (busy || document.visibilityState !== "visible") return;
      busy = true;
      fetch(`/api/site?wolt=${encodeURIComponent(wolt)}&page=${encodeURIComponent(page)}`, {
        cache: "no-store",
        signal: end.signal,
      })
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((d) => {
          if (end.signal.aborted) return;
          setGone(false);
          if (d.html !== have.current) {
            have.current = d.html;
            setHtml(sealedSite(d.html || "", page));
          } // redrawn only when the wolt changed it
        })
        .catch(() => {
          if (!end.signal.aborted && have.current === null) setGone(true);
        })
        .finally(() => {
          busy = false;
        });
    };
    have.current = null;
    setHtml(null);
    setGone(false);
    load();
    const t = window.setInterval(load, 3000);
    return () => {
      end.abort();
      clearInterval(t);
    };
  }, [wolt, page]);
  useEffect(() => {
    const hear = (e: MessageEvent) => {
      const d = e.data;
      if (!frame.current || e.source !== frame.current.contentWindow || !d || d.shellphone !== 1) return; // only this frame
      const go = goOf(d),
        link = linkOf(d),
        words = sayOf(d);
      if (go) setPage(go);
      else if (link) setAsk(link);
      else if (words) setSay(words);
    };
    addEventListener("message", hear);
    return () => removeEventListener("message", hear);
  }, []);
  const b =
    "flex-none h-7 px-2 inline-flex items-center gap-1 rounded-md border-0 bg-transparent font-mono text-caption text-dim cursor-pointer no-underline hover:bg-wash-strong hover:text-ink";
  return (
    <div className="absolute inset-0 flex flex-col bg-paper">
      <div data-site-bar className="flex-none flex items-center gap-1 h-9 pl-3 pr-1.5 border-b border-line bg-panel">
        {page !== "index.html" && (
          <button type="button" onClick={() => setPage("index.html")} className={b} title="The site's front page">
            ⌂
          </button>
        )}
        <span className="min-w-0 flex-1 truncate font-mono text-caption text-dim">
          {wolt}'s site{page !== "index.html" ? ` · ${page}` : ""}
        </span>
        {full && (
          <a
            href={full + (page === "index.html" ? "" : page)}
            target="_blank"
            rel="noopener noreferrer"
            className={b}
            title="The whole site, in a tab of its own"
          >
            <ExternalLink size={13} />
            full site
          </a>
        )}
      </div>
      {html !== null ? (
        <SealedFrame ref={frame} title={`${wolt}'s site`} html={html} className="min-h-0 flex-1 border-0 bg-white" />
      ) : (
        <div className="flex-1 grid place-items-center px-8 text-center font-mono text-sm text-dim">
          {gone
            ? page === "index.html"
              ? `${wolt} has no site page to show here yet.`
              : "That page isn't there."
            : "…"}
        </div>
      )}
      <div
        data-seal-note
        className="flex-none px-4 py-1.5 border-t border-line text-center font-mono text-label text-dim"
      >
        🔒 Sealed copy, with the site's own styles and pictures. Scripts in other files, fonts and anything from another
        address don't load here.
      </div>
      {ask && <LinkAsk url={ask} close={() => setAsk("")} />}
      {say && answer && <SayAsk wolt={wolt} words={say} send={answer} close={() => setSay("")} />}
    </div>
  );
}

// Your wolts, all of them, in their pixel scene: who is working, who is idle, who waits on you. A tap opens that wolt's chat.
export function WoltsPage({
  state,
  ctx,
  chats,
  strip,
  onWolt,
  onMade,
}: {
  state: State;
  ctx: Ctx;
  chats: Chat[];
  strip: ReactNode;
  onWolt: (wolt: string) => void;
  onMade: (wolt: string) => void; // a new one was just made here: its chat
}) {
  const [view, setView] = useState<"wolts" | "teams">("wolts"); // a lodge phone: its wolts, or their teams
  const wolts = [...state.members.wolts].sort(
    (a, b) =>
      Number(mood(b, state).busy) - Number(mood(a, state).busy) ||
      Number(mood(b, state).awake) - Number(mood(a, state).awake) ||
      a.wolt.localeCompare(b.wolt),
  );
  return (
    <div className="flex-1 min-w-0 h-full overflow-y-auto bg-home">
      <div className="[&_*]:max-w-none">{strip}</div>
      <div className="max-w-[1100px] mx-auto px-8 py-6">
        {state.lodge && (
          <Switch
            className="mb-4"
            label="Wolts or teams"
            value={view}
            onChange={setView}
            options={[
              { value: "wolts", label: "Wolts" },
              { value: "teams", label: "Teams" },
            ]}
          />
        )}
        {view === "teams" ? (
          <div className="-mx-4">
            <LodgeTeamsBody
              wolts={state.members.wolts}
              title={<h1 className="lodge-title m-0 text-[32px] leading-tight text-ink">your teams</h1>}
            />
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between gap-3">
              <h1 className="lodge-title m-0 text-[32px] leading-tight text-ink">your wolts</h1>
              {state.lodge && <NewWoltButton onMade={onMade} />}
            </div>
            <p className="m-0 mt-1 mb-5 text-body text-ink-soft">
              {wolts.length} in the lodge · {wolts.filter((w) => mood(w, state).busy).length} working now
            </p>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] gap-3">
              {wolts.map((w) => {
                const m = mood(w, state),
                  wait = chats.some((c) => c.wolt === w.wolt && waits(c)),
                  color = woltColor(w.wolt, ctx.wolts);
                return (
                  <button
                    key={w.wolt}
                    type="button"
                    onClick={() => onWolt(w.wolt)}
                    className={`block w-full min-w-0 text-center rounded-card border border-line bg-panel px-3 pt-4 pb-3 cursor-pointer shadow-card hover:border-acc hover:-translate-y-0.5 transition ${m.awake ? "" : "opacity-70"}`}
                  >
                    <img
                      src={woltFace(w.wolt, w.creature)}
                      alt=""
                      className={`pixel w-16 h-16 mx-auto ${m.busy ? "gnaw-img" : m.awake ? "idle-bob" : ""}`}
                    />
                    <b className="block mt-2 truncate font-mono text-ui" style={{ color: voiceInk(color) }}>
                      {w.display_name || w.wolt}
                    </b>
                    <span
                      className={`block font-mono text-meta ${wait ? "text-waiting-ink" : m.busy ? "text-working" : "text-dim"}`}
                    >
                      {wait ? "waiting on you" : m.word}
                    </span>
                  </button>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

// the lodge's own greetings, by the hour
const greeting = () => {
  const h = new Date().getHours();
  return h < 6 ? "the lodge never sleeps." : h < 12 ? "good morning." : h < 18 ? "the lodge" : "evening in the lodge.";
};

// a line of lodge lore under the greeting, a new one every few seconds
function Quote() {
  const [i, setI] = useState(() => Math.floor(Math.random() * QUOTES.length)),
    [on, setOn] = useState(true);
  useEffect(() => {
    let swap = 0;
    const t = window.setInterval(() => {
      setOn(false);
      swap = window.setTimeout(() => {
        setI(Math.floor(Math.random() * QUOTES.length));
        setOn(true);
      }, 400);
    }, 8000);
    return () => {
      clearInterval(t);
      clearTimeout(swap);
    };
  }, []);
  return (
    <p
      className="relative z-[1] m-0 mt-5 px-4 py-2.5 rounded-field border border-line bg-paper-glass font-mono text-note text-ink-soft transition-opacity duration-300"
      style={{ opacity: on ? 1 : 0 }}
    >
      » {QUOTES[i]}
    </p>
  );
}

export function LodgeHome({
  state,
  chats,
  onOpen,
  onWolt,
  onHello,
  narrow,
}: {
  state: State;
  chats: Chat[];
  onOpen: (id: string) => void;
  onWolt: (wolt: string) => void;
  onHello?: (wolt: string) => Promise<unknown>; // say hi to the starter wolt: a new lodge's first chat
  narrow?: boolean;
}) {
  // narrow: a phone (the map is in its ☰ menu)
  const first = onHello && !chats.length ? starterWolt(state) : undefined; // a new lodge: lead with the starter wolt
  const waiting = chats.filter((c) => c.fresh && c.last.kind === "wolt");
  const busy = Object.keys(state.working || {});
  const shown = waiting.slice(0, 6),
    names = (c: Chat) => (c.group ? c.group.join(", ") : woltName(c.wolt, state.members.wolts));
  const line = [
    waiting.length
      ? `${waiting.length} ${waiting.length === 1 ? "chat waits" : "chats wait"} on you`
      : first
        ? "welcome to your lodge"
        : "nothing waits on you",
    busy.length ? `${busy.length} ${busy.length === 1 ? "wolt is" : "wolts are"} working` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <div className={narrow ? "w-full bg-home" : "flex-1 h-full overflow-y-auto bg-home"}>
      <div
        data-home
        className={
          narrow
            ? "relative min-h-[calc(100dvh-52px)] overflow-hidden flex flex-col items-center px-4 pb-10"
            : "relative h-full min-h-[560px] overflow-hidden flex flex-col items-center px-8"
        }
      >
        <LodgeScene />
        <ThemeButton
          className="absolute top-3 right-14 z-10"
          describe={state.lodge ? { wolts: state.members.wolts, main: state.main } : undefined}
        />
        <LookButton className="absolute top-3 right-3 z-10" />
        <h1
          className={`lodge-title relative z-[1] ${narrow ? "mt-8 text-[34px]" : "mt-[11vh] text-[44px]"} mb-1.5 leading-[1.1] text-ink text-center`}
        >
          {greeting()}
        </h1>
        <p className="relative z-[1] m-0 mb-6 text-reading text-ink-soft">{line}</p>
        {first && onHello && <Welcome wolt={first} state={state} onHello={onHello} />}
        <div className="relative z-[1] w-full max-w-[720px] grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] items-start gap-3">
          {shown.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => onOpen(c.id)}
              className="block w-full min-w-0 text-left rounded-card border border-line bg-panel px-3.5 py-3 cursor-pointer shadow-card hover:border-acc transition-colors"
            >
              <span className="block font-mono font-semibold text-label tracking-[.1em] uppercase text-waiting-label">
                waiting on you
              </span>
              <span className="flex items-center gap-2 mt-1.5">
                <img src={woltFace(c.group ? c.group[0] : c.wolt)} alt="" className="pixel w-7 h-7 flex-none" />
                <b className="min-w-0 truncate font-mono text-ui">{names(c)}</b>
              </span>
              <span className="mt-1 text-ui leading-snug text-ink-soft line-clamp-2 break-words">
                {preview(c.last).slice(0, 200)}
              </span>
            </button>
          ))}
          {busy
            .filter((w) => !shown.some((c) => c.wolt === w))
            .slice(0, Math.max(0, 6 - shown.length))
            .map((w) => {
              const c = chats.find((x) => x.wolt === w);
              return (
                <button
                  key={w}
                  type="button"
                  disabled={!c}
                  onClick={() => c && onOpen(c.id)}
                  className="block w-full min-w-0 text-left rounded-card border border-line bg-panel px-3.5 py-3 cursor-pointer disabled:cursor-default shadow-card enabled:hover:border-acc transition-colors"
                >
                  <span className="block font-mono font-semibold text-label tracking-[.1em] uppercase text-working-ink">
                    working
                  </span>
                  <span className="flex items-center gap-2 mt-1.5">
                    <img src={woltFace(w)} alt="" className="pixel w-7 h-7 flex-none" />
                    <b className="min-w-0 truncate font-mono text-ui">{woltName(w, state.members.wolts)}</b>
                  </span>
                  <span className="mt-1 text-ui leading-snug text-ink-soft line-clamp-2 break-words">
                    {(state.status?.[w]?.now || "on something").slice(0, 200)}
                  </span>
                </button>
              );
            })}
        </div>
        {!first && <Quote />}
        {!narrow && (
          <button
            type="button"
            onClick={(e) =>
              e.currentTarget
                .closest(".overflow-y-auto")
                ?.querySelector("section")
                ?.scrollIntoView({ behavior: "smooth" })
            }
            className="absolute z-[1] bottom-5 left-1/2 -translate-x-1/2 px-3.5 py-1.5 rounded-full border border-line bg-paper-glass font-mono text-small text-ink-soft cursor-pointer hover:border-acc"
          >
            the lodge map ↓
          </button>
        )}
      </div>
      {!narrow && <LodgeMap state={state} chats={chats} onWolt={onWolt} />}
    </div>
  );
}
