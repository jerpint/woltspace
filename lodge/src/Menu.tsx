// The ☰ menu: this room's settings (people and agents live on their own cards, pulled down on the chats). It slides in from the left, like Slack's.
import { useEffect, useState } from "react";
import {
  AlarmClock,
  Bell,
  BellOff,
  BellRing,
  Check,
  ChevronRight,
  Download,
  Hammer,
  Mail,
  Plus,
  X,
  Home as HomeIcon,
  Map as MapIcon,
  MessageCircle,
  PawPrint,
  Settings,
  Squirrel,
  UserPlus,
} from "lucide-react";
import { call, relayHost, relayRoom } from "./relay";
import { LinkModal, roomInvite } from "./InviteModal";
import { LinkRoom } from "./LinkRoom";
import type { Person, Wolt } from "./room";
import { IconButton } from "./ui/Button";
import { MenuRow } from "./ui/parts";
import { Press } from "./ui/Press";
import { installApp, installHelp, installKind, watchInstall } from "./install";

const row =
  "flex items-center gap-3 w-full px-4 py-2.5 border-0 bg-transparent text-left text-reading text-ink no-underline cursor-pointer active:bg-panel";
const sec = "px-4 pt-4 pb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim";

export type MenuPlace = "chats" | "home" | "wolts" | "map" | "apps" | "wolves";
export function Menu({
  open,
  panel,
  scrim,
  touch,
  close,
  title,
  me,
  host,
  wolts,
  people,
  push,
  freshCount,
  onThreads,
  onAgent,
  onEveryone,
  guestAgents,
  nav,
  onSettings,
  onInbox,
}: {
  // a lodge phone on a phone: the rail's places. "wolves" is left out for a shared room, which has none
  nav?: {
    at: string;
    go: (to: Exclude<MenuPlace, "map" | "apps" | "wolves"> | "map" | "apps" | "wolves") => void;
    waiting: number;
    lodge?: boolean;
  };
  onSettings?: () => void; // a lodge phone: the lodge's own settings, in a sheet
  onInbox?: () => void; // a lodge phone: the mail waiting for its wolts, in a sheet
  open: boolean;
  panel: React.RefObject<HTMLElement | null>;
  scrim: React.RefObject<HTMLDivElement | null>;
  touch: React.DOMAttributes<HTMLElement>;
  close: () => void;
  title: string;
  me: string;
  host?: string;
  wolts: Wolt[];
  people: Person[];
  push: { state: "ask" | "on" | "off" | "none"; turnOn: () => void };
  freshCount: number;
  onThreads: () => void;
  onAgent: () => void;
  onEveryone: () => void;
  main?: string | null;
  looks?: Record<string, Record<string, string>>;
  faces?: Record<string, string>;
  guestAgents?: boolean; // undefined: a host from before 0.0.7, which can't take agents through the relay
}) {
  // while a finger drags it, App moves these two directly; otherwise the classes below decide
  return (
    <>
      <div
        ref={scrim}
        onClick={close}
        {...touch}
        className={`absolute inset-0 z-menu bg-scrim transition-opacity duration-200 ${open ? "opacity-100" : "opacity-0 pointer-events-none"}`}
      />
      <aside
        ref={panel}
        aria-hidden={!open}
        {...touch}
        className={`absolute inset-y-0 left-0 z-menu-panel w-[84%] max-w-[360px] bg-paper flex flex-col shadow-drawer will-change-transform transition-transform duration-[220ms] ease-[cubic-bezier(.2,.8,.2,1)] ${open ? "" : "-translate-x-full"}`}
      >
        {/* leaves room on the left for the ☰/✕ button, which stays on top in the same spot */}
        <div className="flex-none flex items-center gap-2.5 pl-[60px] pr-4 pt-[calc(14px+env(safe-area-inset-top))] pb-3 bg-panel border-b border-line">
          <div className="min-w-0">
            <div className="font-mono font-semibold text-acc">shellphone</div>
            <div className="font-mono text-meta text-dim truncate">{me}</div>
          </div>
        </div>
        <div className="flex-1 overflow-y-auto overscroll-contain pb-5">
          {nav && (
            <>
              <div className={sec}>The lodge</div>
              {(
                [
                  ["chats", "Messages", MessageCircle],
                  ["home", "Home", HomeIcon],
                  ["wolts", "Wolts", PawPrint],
                  ["map", "The lodge map", MapIcon],
                  ["apps", "Apps", Hammer],
                  ["wolves", "Wolves", AlarmClock],
                ] as const
              )
                .filter(([k]) => k !== "wolves" || nav.lodge)
                .map(([k, label, Icon]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => nav.go(k)}
                    className={`${row} ${nav.at === k ? "bg-acc-selected" : ""}`}
                  >
                    <Icon size={20} className="text-acc" />
                    <span className="flex-1">{label}</span>
                    {k === "chats" && nav.waiting > 0 && (
                      <span className="min-w-5 h-5 px-1.5 grid place-items-center rounded-full bg-acc text-white font-mono text-meta">
                        {nav.waiting}
                      </span>
                    )}
                    {nav.at === k && <Check size={20} className="text-acc" />}
                  </button>
                ))}
            </>
          )}
          <div className={sec}>Your rooms</div>
          <button type="button" onClick={close} className={`${row} bg-acc-selected`}>
            <img src="/room-icon.png" alt="" className="w-[30px] h-[30px] rounded-full" />
            <span className="flex-1 min-w-0 truncate font-mono font-semibold text-sm">
              <span className="text-dim font-normal">~/</span>
              {title}
            </span>
            <Check size={20} className="text-acc" />
          </button>
          <OtherRooms row={row} />
          <div className={sec}>This room</div>
          {onSettings && (
            <MenuRow
              lead={<Settings size={20} className="text-acc" />}
              onClick={() => {
                close();
                onSettings();
              }}
              aside={<ChevronRight size={20} className="text-acc" />}
            >
              Lodge settings<small className="block text-xs text-dim">Engines, models, idle sessions, connectors</small>
            </MenuRow>
          )}
          {onInbox && (
            <MenuRow
              lead={<Mail size={20} className="text-acc" />}
              onClick={() => {
                close();
                onInbox();
              }}
              aside={<ChevronRight size={20} className="text-acc" />}
            >
              Inbox<small className="block text-xs text-dim">Mail waiting for your wolts</small>
            </MenuRow>
          )}
          <InstallRow />
          {!relayRoom && (
            <MenuRow
              lead={
                push.state === "on" ? (
                  <BellRing size={20} className="text-acc" />
                ) : push.state === "ask" ? (
                  <Bell size={20} className="text-acc" />
                ) : (
                  <BellOff size={20} className="text-dim" />
                )
              }
              onClick={push.state === "ask" ? push.turnOn : undefined}
              aside={
                push.state === "on" ? (
                  <Check size={20} className="text-go" />
                ) : push.state === "ask" ? (
                  <span className="font-mono font-semibold text-xs text-white bg-acc rounded-lg px-2.5 py-1">
                    turn on
                  </span>
                ) : undefined
              }
            >
              Notifications
              <small className="block text-xs text-dim">
                {push.state === "on"
                  ? "On for this phone"
                  : push.state === "ask"
                    ? "Tap to turn on for this phone"
                    : push.state === "none"
                      ? "This shell doesn't send notifications yet"
                      : "Not available here (add the app to your home screen)"}
              </small>
            </MenuRow>
          )}
          {!relayRoom && <LinkRoom open={open} row={row} />}
          {relayHost && <Invite />}
          {relayRoom && !relayHost && (
            <div className={`${row} cursor-default`}>
              <UserPlus size={20} className="text-dim" />
              <span className="flex-1 text-dim">
                Invite humans
                <small className="block text-xs">
                  Only {people.find((p) => p.email === host)?.name || "the host"} can invite humans. Message them to
                  ask.
                </small>
              </span>
            </div>
          )}
          {!relayRoom && (
            <MenuRow
              lead={<Squirrel size={20} className="text-acc" />}
              onClick={() => {
                close();
                onAgent();
              }}
              aside={<ChevronRight size={20} className="text-acc" />}
            >
              Add an agent<small className="block text-xs text-dim">An invite for your wolt or any AI agent</small>
            </MenuRow>
          )}
          {relayRoom && guestAgents !== undefined && (relayHost || guestAgents) && (
            <MenuRow
              lead={<Squirrel size={20} className="text-acc" />}
              onClick={() => {
                close();
                onAgent();
              }}
              aside={<ChevronRight size={20} className="text-acc" />}
            >
              Bring your agent
              <small className="block text-xs text-dim">Experimental: your own agent, from your computer</small>
            </MenuRow>
          )}
          {relayHost && guestAgents !== undefined && <GuestAgents on={guestAgents} />}
        </div>
      </aside>
    </>
  );
}

// The host passes the room's invite link on: a small window with the link, Copy and Share. Whoever opens it picks a name.
function Invite() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <MenuRow
        lead={<UserPlus size={20} className="text-acc" />}
        onClick={() => setOpen(true)}
        aside={<ChevronRight size={20} className="text-acc" />}
      >
        Invite humans
        <small className="block text-xs text-dim break-all">Send it to a friend: they open it and pick a name</small>
      </MenuRow>
      {open && (
        <LinkModal
          title="Invite humans"
          sub="Anyone with this link comes in and picks a name"
          get={roomInvite}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

// The host's switch for agents that guests bring: off cuts them off at once (their keys stop working through the relay)
function GuestAgents({ on }: { on: boolean }) {
  const [busy, setBusy] = useState(false);
  const flip = async () => {
    setBusy(true);
    await call("/api/guest-agents", { method: "POST", body: JSON.stringify({ on: !on }) }).catch(() => null);
    setBusy(false); // the room's next state says where it stands
  };
  return (
    <MenuRow
      lead={<Squirrel size={20} className={on ? "text-acc" : "text-dim"} />}
      onClick={flip}
      disabled={busy}
      aside={
        <span
          className={`font-mono font-semibold text-xs rounded-lg px-2.5 py-1 ${on ? "text-white bg-acc" : "text-dim bg-panel border border-line"}`}
        >
          {on ? "on" : "off"}
        </span>
      }
    >
      Guests' agents
      <small className="block text-xs text-dim">
        {on
          ? "Guests may bring their own agents. Tap to turn off"
          : "Off: guests' agents can't hear or post. Tap to allow"}
      </small>
    </MenuRow>
  );
}

// Other shellphone rooms, kept on this phone only (localStorage): the lodge never sees their links or keys,
// and nothing from those rooms reaches the lodge or its wolts. Each is a plain link out.
type OtherRoom = { name: string; url: string };
const ROOMS_KEY = "lodge.rooms";
function loadRooms(): OtherRoom[] {
  try {
    const v = JSON.parse(localStorage.getItem(ROOMS_KEY) || "[]");
    return Array.isArray(v)
      ? v.filter((r) => r && typeof r.name === "string" && typeof r.url === "string" && r.url.startsWith("https://"))
      : [];
  } catch {
    return [];
  }
}
// One-tap add: a link to this app ending in #addroom=NAME&url=ENCODED_LINK saves that room on this phone,
// then the address is cleaned. The part after # never reaches any server, so the lodge still never sees it.
if (typeof location !== "undefined" && location.hash.startsWith("#addroom=")) {
  try {
    const q = new URLSearchParams(location.hash.slice(1)),
      name = (q.get("addroom") || "").trim().slice(0, 40),
      url = new URL(q.get("url") || "");
    if (name && url.protocol === "https:") {
      const rooms = loadRooms().filter((r) => r.name !== name);
      localStorage.setItem(ROOMS_KEY, JSON.stringify([...rooms, { name, url: url.toString() }]));
    }
  } catch {
    /* a bad link adds nothing */
  }
  history.replaceState(history.state, "", location.pathname + location.search);
}
function OtherRooms({ row }: { row: string }) {
  const [rooms, setRooms] = useState<OtherRoom[]>(loadRooms);
  // rooms the lodge keeps for its owner (rooms.json beside the page, behind the lodge's own login): no tap needed
  const [lodgeRooms, setLodgeRooms] = useState<OtherRoom[]>([]);
  useEffect(() => {
    if (relayRoom) return;
    fetch("/rooms.json", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok && /json/.test(r.headers.get("content-type") || "") ? r.json() : []))
      .then((v) =>
        setLodgeRooms(
          Array.isArray(v)
            ? v.filter(
                (r) => r && typeof r.name === "string" && typeof r.url === "string" && r.url.startsWith("https://"),
              )
            : [],
        ),
      )
      .catch(() => {});
  }, []);
  const save = (next: OtherRoom[]) => {
    setRooms(next);
    try {
      localStorage.setItem(ROOMS_KEY, JSON.stringify(next));
    } catch {
      /* private mode */
    }
  };
  const add = () => {
    const url = (window.prompt("Paste the room's link (https://…)") || "").trim();
    if (!url) return;
    let u: URL;
    try {
      u = new URL(url);
    } catch {
      window.alert("That isn't a link.");
      return;
    }
    if (u.protocol !== "https:") {
      window.alert("Only https links.");
      return;
    }
    const name = (window.prompt("A name for this room", u.hostname.split(".")[0]) || "").trim().slice(0, 40);
    if (!name) return;
    save([...rooms.filter((r) => r.name !== name), { name, url: u.toString() }]);
  };
  const remove = (name: string) => {
    if (window.confirm(`Remove ${name} from this phone?`)) save(rooms.filter((r) => r.name !== name));
  };
  return (
    <>
      {lodgeRooms
        .filter((l) => !rooms.some((r) => r.name === l.name))
        .map((r) => (
          <a key={"lodge-" + r.name} href={r.url} target="_blank" rel="noopener noreferrer" className={row}>
            <img src="/room-icon.png" alt="" className="w-[30px] h-[30px] rounded-full" />
            <span className="flex-1 min-w-0 truncate font-mono font-semibold text-sm">
              <span className="text-dim font-normal">~/</span>
              {r.name}
            </span>
            <ChevronRight size={20} className="text-acc" />
          </a>
        ))}
      {rooms.map((r) => (
        <div key={r.name} className={row}>
          <a
            href={r.url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-3 flex-1 min-w-0 no-underline text-ink"
          >
            <img src="/room-icon.png" alt="" className="w-[30px] h-[30px] rounded-full" />
            <span className="flex-1 min-w-0 truncate font-mono font-semibold text-sm">
              <span className="text-dim font-normal">~/</span>
              {r.name}
            </span>
            <ChevronRight size={20} className="text-acc" />
          </a>
          <IconButton
            size="xs"
            tone="plain"
            press="none"
            label={`Remove ${r.name}`}
            icon={<X size={16} />}
            onClick={() => remove(r.name)}
          />
        </div>
      ))}
      <MenuRow lead={<Plus size={20} className="text-acc" />} onClick={add}>
        <span className="text-dim">
          Add a room<small className="block text-xs">A link to another shellphone room, kept on this phone only</small>
        </span>
      </MenuRow>
    </>
  );
}

// Install the page as an app: the browser's own prompt where there is one, Safari's steps where there is none.
function InstallRow() {
  const [kind, setKind] = useState(installKind);
  const [help, setHelp] = useState(false);
  useEffect(() => watchInstall(() => setKind(installKind())), []);
  if (!kind) return null;
  return (
    <>
      <Press
        press="none"
        className={row}
        onClick={() => (kind === "prompt" ? installApp() : setHelp(!help))}
        aria-expanded={kind === "prompt" ? undefined : help}
      >
        <Download size={20} className="text-acc" />
        <span className="flex-1">
          Install Lodge<small className="block text-xs text-dim">Open the Lodge from its own icon</small>
        </span>
        <ChevronRight size={20} className="text-acc" />
      </Press>
      {help && (
        <div className="px-4 pb-3 text-sm text-dim" role="status">
          {installHelp(kind)}
        </div>
      )}
    </>
  );
}
