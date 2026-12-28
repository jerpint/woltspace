// Someone's card, opened from the strip: who they are, what they're up to right now, and the chats they're in.
// For a wolt: who keeps it and where it's gnawing. For a person: their wolts. Tap a chat to go there.
import { previewText } from "./quotes.js";
import { useEffect, useState } from "react";
import { MessageCircle, SquarePen } from "lucide-react";
import { Sheet, Grabber } from "./ui/Sheet";
import { Action, Actions, Chip, Row, Section, Dot } from "./ui/parts";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Face } from "./ui/Face";
import { appLink, canOpenApp, type LodgeApp } from "./apps";
import type { Wolt } from "./room";
import { Play, Plus, Square, SquareTerminal, X } from "lucide-react";
import { HatGrid, putFace, putLook } from "./HatShop";
import { woltColor, woltFace, tint, voiceInk } from "./Message";
import type { Msg, State } from "./room";
import { personAvatar, verbs } from "./sprites";
import { NO_HAT, woltHat, worn } from "./hats";
import { useTick } from "./useTick";
import { mood, type Who } from "./WoltStrip";
import { ago, threadTitle, ThreadHat } from "./Threads";
import { WoltSettings, WoltMemory } from "./WoltSettings";
import { fetchWolves, friendlyWhen, scheduleWords, type WolfCron, type WolvesData } from "./wolf";

type Person = (email: string) => { name: string; color: string };

export function Profile({
  who,
  state,
  person,
  msgs,
  onOpen,
  onPick,
  onClose,
  onSession,
  onMessage,
  onNewChat,
  onWolves,
}: {
  who: Who;
  state: State;
  person: Person;
  msgs: Msg[];
  onOpen: (thread: string) => void;
  onPick: (who: Who) => void;
  onClose: () => void;
  onSession?: (wolt: string, session: string) => void; // a lodge phone: the wolt's sessions are listed, and one tap talks to one
  onMessage?: (wolt: string) => void;
  onNewChat?: (wolt: string) => void; // a lodge phone: the wolt's chat, or a new one with it
  onWolves?: (wolt: string) => void; // a lodge phone: that wolt's wolves, in the full sheet
}) {
  const isWolt = who.startsWith("w:"),
    key = who.slice(2);
  const w = isWolt ? state.members.wolts.find((x) => x.wolt === key) : undefined;
  const p = !isWolt ? state.members.people.find((x) => x.email === key) : undefined;
  // a lodge phone: pausing, crowning and removing are not wired to the lodge yet, so they stay off, and the hat
  // lives in its own row at the bottom rather than behind the face
  const lodge = !!onSession;
  const tick = useTick(!!w && mood(w, state).busy); // a busy wolt's line of lore changes every few seconds, like in the chats
  if (!w && !p) return null;
  const color = w ? woltColor(w.wolt, state.members.wolts) : person(p!.email).color;
  const face = w ? woltFace(w.wolt, w.creature) : personAvatar(p!.name, color, worn.people[p!.email]);
  const name = w ? w.display_name || w.wolt : p!.name;
  const m = w ? mood(w, state) : null;
  const byId = new Map(msgs.map((x) => [x.id, x]));
  // the chats they're in: wherever they said something, newest first, with what they last said there
  const mine = msgs.filter((x) =>
    w ? x.kind === "wolt" && x.wolt === w.wolt : x.kind === "human" && x.email === p!.email,
  );
  const chats = new Map<string, Msg>();
  for (const x of mine) chats.set(x.thread || x.id, x);
  const threads = new Set(msgs.map((x) => x.thread).filter(Boolean)); // a chat is a message with replies, or one a person started
  const rows = [...chats.entries()]
    .filter(([id]) => {
      const r = byId.get(id);
      return !!r && !r.thread && (threads.has(id) || r.kind === "human");
    })
    .sort((a, b) => b[1].at - a[1].at);
  const working = w ? state.working_in?.[w.wolt] || [] : [];
  const last = mine[mine.length - 1];
  const wolts = p ? state.members.wolts.filter((x) => x.owner === p.email) : [];
  const keeper = w ? state.members.people.find((x) => x.email === w.owner) : undefined;
  // what you may change here, the same as the room allows: your own hat; your own wolts (any wolt, for the host)
  const meP = state.members.people.find((x) => x.email === state.me),
    guest = !!meP?.guest;
  const mayWolt = !!w && !guest && (state.me === state.host || w.owner === state.me);
  const mayHat = w ? mayWolt : p!.email === state.me && !guest;
  const hatNow = w ? woltHat(w.wolt, state.looks) || NO_HAT : (state.faces?.[p!.email] || "").replace(/^hat-/, "");
  const sec = "mt-4 mb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim";
  return (
    <Sheet
      label={name}
      onClose={onClose}
      head={(bye) => (
        <>
          <div
            className="flex-none px-4 pt-2 pb-3"
            style={{ background: `linear-gradient(${tint(color, 0.78)}, transparent)` }}
          >
            <Grabber />
            <div className="flex items-center gap-3">
              {/* the hat is changed in its own row further down (lodge phone), not behind the face */}
              <span className={`relative flex-none ${m?.busy ? "" : "idle-bob"}`}>
                <img src={face} alt="" className={`pixel block w-[72px] h-[72px] ${m?.busy ? "gnaw-img" : ""}`} />
              </span>
              <div className="min-w-0 flex-1">
                <div className="font-mono font-bold text-lg truncate" style={{ color: voiceInk(color) }}>
                  {name}
                  {w && state.main === w.wolt && (
                    <span className="ml-1 text-acc text-base" title="main agent">
                      ★
                    </span>
                  )}
                </div>
                <div className="font-mono text-small text-dim truncate">
                  {w ? (
                    <>
                      {w.creature} ·{" "}
                      {keeper ? (
                        <button
                          type="button"
                          onClick={() => onPick("p:" + keeper.email)}
                          className="p-0 border-0 bg-transparent font-mono text-small text-acc cursor-pointer"
                        >
                          {keeper.name}'s
                        </button>
                      ) : (
                        "a guest's"
                      )}{" "}
                      wolt{state.main === w.wolt ? " · main agent" : ""}
                    </>
                  ) : p!.email === state.me ? (
                    "you"
                  ) : p!.guest ? (
                    "guest"
                  ) : (
                    "human"
                  )}
                </div>
                <div className="mt-1 font-mono text-small">
                  {m ? (
                    m.busy ? (
                      <span key={tick} className="lore new font-semibold">
                        {verbs(w!.creature)[(tick + w!.wolt.length) % verbs(w!.creature).length]}
                      </span>
                    ) : (
                      <span className={m.awake ? "text-go" : "text-dim"}>● {m.word}</span>
                    )
                  ) : (
                    <span className="text-dim">
                      {last ? `last said something ${ago(last.at)}` : "hasn't said anything yet"}
                    </span>
                  )}
                  {m && last && <span className="text-dim"> · last spoke {ago(last.at)}</span>}
                </div>
              </div>
              <IconButton
                press="none"
                label="Close"
                size="md"
                icon={<X size={18} />}
                onClick={bye}
                className="self-start"
              />
            </div>
          </div>
        </>
      )}
    >
      {() => (
        <>
          {w && lodge && <WoltMore w={w} color={color} onMessage={onMessage} onNewChat={onNewChat} />}
          {w && onSession && <Sessions wolt={w.wolt} pick={(s) => onSession(w.wolt, s)} />}
          {w && lodge && <WoltAbout w={w} onWolves={onWolves} />}
          {w && lodge && mayWolt && <WoltSettings key={w.wolt} w={w} />}
          {w && lodge && mayWolt && <WoltMemory key={w.wolt} w={w} />}
          {w && lodge && mayWolt && <ArchiveWolt wolt={w.wolt} done={onClose} />}
          {w?.paused && (
            <p className="mt-2 text-note text-dim">
              Paused: it hears nothing in this room, a tag included, and can't post.
            </p>
          )}
          {working.length > 0 && (
            <>
              <div className={sec}>Working on it now</div>
              {working.map((t) => {
                const r = byId.get(t);
                return (
                  <button
                    type="button"
                    key={t || "main"}
                    onClick={() => t && onOpen(t)}
                    className="w-full flex items-center gap-2 py-2 px-2.5 mb-1 rounded-xl border border-line bg-panel gnaw-row text-left cursor-pointer"
                  >
                    {t && <ThreadHat id={t} className="w-5 h-5" />}
                    <span className="flex-1 min-w-0 truncate font-mono text-ui font-semibold">
                      {t ? threadTitle(r) : "a new chat"}
                    </span>
                    <span className="lore font-mono text-meta font-semibold">gnawing…</span>
                  </button>
                );
              })}
            </>
          )}
          {wolts.length > 0 && (
            <>
              <div className={sec}>Their wolts</div>
              <div className="flex flex-wrap gap-2">
                {wolts.map((x) => {
                  const xm = mood(x, state);
                  return (
                    <button
                      type="button"
                      key={x.wolt}
                      onClick={() => onPick("w:" + x.wolt)}
                      className="flex items-center gap-1.5 pl-1 pr-2.5 py-1 rounded-full border border-line bg-surface cursor-pointer"
                    >
                      <Face src={woltFace(x.wolt, x.creature)} size="sm" busy={xm.busy} />
                      <span
                        className="font-mono text-note font-semibold"
                        style={{ color: voiceInk(woltColor(x.wolt, state.members.wolts)) }}
                      >
                        {x.display_name || x.wolt}
                      </span>
                      <span className={`font-mono text-label ${xm.busy ? "lore font-semibold" : "text-dim"}`}>
                        {xm.busy ? "gnawing…" : xm.word}
                      </span>
                    </button>
                  );
                })}
              </div>
            </>
          )}
          {/* a little more about them, for when the card is pulled up */}
          <div className={sec}>In this room</div>
          <div className="grid grid-cols-3 gap-2">
            {[
              [String(mine.length), mine.length === 1 ? "message" : "messages"],
              [String(rows.length), rows.length === 1 ? "chat" : "chats"],
              [
                mine.length
                  ? new Date(mine[0].at * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" })
                  : "—",
                "first said hi",
              ],
            ].map(([n, l]) => (
              <div key={l} className="rounded-xl border border-line bg-surface px-2 py-2 text-center">
                <div className="font-mono font-bold text-title" style={{ color: voiceInk(color) }}>
                  {n}
                </div>
                <div className="font-mono text-label text-dim">{l}</div>
              </div>
            ))}
          </div>
          <div className={sec}>Chats {name === "you" ? "" : "they're in"}</div>
          {rows.length === 0 && <p className="text-sm text-dim py-2">No chats yet.</p>}
          {rows.map(([id, x]) => (
            <Row
              key={id}
              lead={<ThreadHat id={id} className="flex-none w-6 h-6" />}
              title={threadTitle(byId.get(id))}
              line={(previewText(x.text || "") || (x.audio ? "voice note" : x.files?.length || x.file ? "a file" : ""))
                .replace(/\s+/g, " ")
                .slice(0, 90)}
              aside={ago(x.at)}
              onClick={() => onOpen(id)}
            />
          ))}
          {lodge && mayHat && (
            <>
              <div className={sec}>Hat</div>
              <div className="-mx-4">
                <HatGrid
                  off={w ? NO_HAT : ""}
                  hat={hatNow}
                  put={(h) => (w ? putLook(w.wolt, state.looks?.[w.wolt], h) : putFace(h))}
                />
              </div>
            </>
          )}
        </>
      )}
    </Sheet>
  );
}

// a lodge phone: the wolt's live sessions on your lodge, newest first. Tap one to talk to it; ▸_ opens its terminal.
type Session = { name: string; title: string; summary: string; at: number; terminal: string; openable?: boolean };
const lastSessions = new Map<string, Session[]>(); // what each wolt's list held last time: shown at once, then refreshed
function Sessions({ wolt, pick, current }: { wolt: string; pick: (name: string) => void; current?: string }) {
  const [list, setListNow] = useState<Session[] | null>(lastSessions.get(wolt) || null),
    [err, setErr] = useState(false);
  const setList = (next: Session[] | ((l: Session[] | null) => Session[])) =>
    setListNow((l) => {
      const v = typeof next === "function" ? next(l) : next;
      lastSessions.set(wolt, v);
      return v;
    });
  // stopping takes two taps: the first asks, the second stops. A stopped session keeps its work and can be resumed.
  const [asking, setAsking] = useState(""),
    [stopping, setStopping] = useState(""),
    [note, setNote] = useState("");
  useEffect(() => {
    let on = true;
    fetch(`/api/sessions?wolt=${encodeURIComponent(wolt)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d) => {
        if (on) setList(d.sessions || []);
      })
      .catch(() => {
        if (on && !lastSessions.has(wolt)) setErr(true);
      });
    return () => {
      on = false;
    };
  }, [wolt]);
  const stop = async (name: string) => {
    setStopping(name);
    setAsking("");
    setNote("");
    try {
      const r = await fetch("/api/sessions/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wolt, name }),
      });
      if (r.ok) setList((l) => (l || []).filter((s) => s.name !== name));
      else setNote((await r.json().catch(() => ({}))).error || "couldn't stop it");
    } catch {
      setNote("couldn't stop it");
    }
    setStopping("");
  };
  const short = (n: string) => n.replace(`${wolt}-`, "").replace(/-[0-9a-f]{6}$/, ""); // softie-fuzzy-dam-f56420: fuzzy-dam
  const since = (t: number) => {
    const s = Date.now() / 1000 - t;
    return s < 60
      ? "now"
      : s < 3600
        ? `${Math.floor(s / 60)}m`
        : s < 86400
          ? `${Math.floor(s / 3600)}h`
          : `${Math.floor(s / 86400)}d`;
  };
  return (
    <div className="mt-3">
      <div className="mb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim">
        Sessions{list ? ` · ${list.length}` : ""}
      </div>
      {err ? (
        <p className="text-ui text-dim">The lodge isn't answering.</p>
      ) : !list ? (
        <p className="text-ui text-dim">…</p>
      ) : !list.length ? (
        <p className="text-ui text-dim">No live session. Say something in its chat to start one.</p>
      ) : (
        list.map((s) => (
          <div key={s.name} className="flex items-center gap-2 py-2 border-t border-line">
            <button
              type="button"
              onClick={() => pick(s.name)}
              className="flex-1 min-w-0 p-0 border-0 bg-transparent text-left cursor-pointer active:opacity-60"
            >
              <span className="flex items-baseline gap-2">
                <b className="truncate font-mono text-chat text-acc">{short(s.name)}</b>
                {s.name === current && (
                  <span className="flex-none text-label font-mono font-semibold text-white bg-acc rounded px-1">
                    NOW
                  </span>
                )}
                <small className="ml-auto flex-none text-dim text-small">{since(s.at)}</small>
              </span>
              <span className="block truncate text-note text-dim">{s.title || s.summary || ""}</span>
            </button>
            {s.terminal && (
              <a
                href={s.terminal}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`${s.name}: terminal`}
                className="flex-none w-9 h-9 grid place-items-center rounded-lg border border-line bg-surface text-acc no-underline"
              >
                <SquareTerminal size={17} />
              </a>
            )}
            {asking === s.name ? (
              <button
                type="button"
                onClick={() => stop(s.name)}
                className="flex-none h-9 px-2.5 rounded-lg border border-acc bg-acc text-white font-mono text-small font-semibold cursor-pointer"
              >
                Stop?
              </button>
            ) : (
              <IconButton
                press="none"
                label={`${s.name}: stop`}
                size="md"
                tone="outline"
                disabled={stopping === s.name}
                onClick={() => setAsking(s.name)}
                icon={<Square size={15} />}
              />
            )}
          </div>
        ))
      )}
      {note && <p className="mt-1 text-xs text-acc">{note}</p>}
      {list && (
        <Earlier
          wolt={wolt}
          short={short}
          since={since}
          pick={pick}
          woke={(s) => setList((l) => [s, ...(l || []).filter((x) => x.name !== s.name)])}
        />
      )}
    </div>
  );
}

// the wolt's sessions that are not running any more, asked for only when opened. ▸ wakes one with its work; it then
// sits with the live ones above, to talk to.
function Earlier({
  wolt,
  short,
  since,
  pick,
  woke,
}: {
  wolt: string;
  short: (n: string) => string;
  since: (t: number) => string;
  pick: (name: string) => void;
  woke: (s: Session) => void;
}) {
  const [list, setList] = useState<Session[] | null>(null),
    [open, setOpen] = useState(false),
    [waking, setWaking] = useState(""),
    [note, setNote] = useState("");
  const show = async () => {
    setOpen(true);
    setNote("");
    try {
      const r = await fetch(`/api/sessions?wolt=${encodeURIComponent(wolt)}&earlier=1`);
      if (!r.ok) throw new Error();
      setList((await r.json()).sessions || []);
    } catch {
      setNote("The lodge isn't answering.");
    }
  };
  const wake = async (s: Session) => {
    setWaking(s.name);
    setNote("");
    try {
      const r = await fetch("/api/sessions/resume", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wolt, name: s.name }),
      });
      if (r.ok) {
        setList((l) => (l || []).filter((x) => x.name !== s.name));
        woke({ ...s, at: Date.now() / 1000 });
      } else setNote((await r.json().catch(() => ({}))).error || "couldn't resume it");
    } catch {
      setNote("couldn't resume it");
    }
    setWaking("");
  };
  if (!open)
    return (
      <LinkButton tone="quiet" underline onClick={show} className="mt-2">
        Earlier sessions
      </LinkButton>
    );
  return (
    <div className="mt-3">
      <div className="mb-1 font-mono font-semibold text-label tracking-[.08em] uppercase text-dim">
        Earlier{list ? ` · ${list.length}` : ""}
      </div>
      {!list ? (
        !note && <p className="text-ui text-dim">…</p>
      ) : !list.length ? (
        <p className="text-ui text-dim">No earlier session the lodge still lists.</p>
      ) : (
        list.map((s) => (
          <div key={s.name} className="flex items-center gap-2 py-2 border-t border-line">
            <LinkButton tone="quiet" onClick={() => pick(s.name)} className="flex-1 min-w-0 text-left block">
              <span className="flex items-baseline gap-2">
                <b className="truncate font-mono text-chat text-dim">{short(s.name)}</b>
                <small className="ml-auto flex-none text-dim text-small">{since(s.at)}</small>
              </span>
              <span className="block truncate text-note text-dim">{s.title || s.summary || ""}</span>
            </LinkButton>
            {s.openable !== false && (
              <IconButton
                press="none"
                label={`${s.name}: resume`}
                size="md"
                tone="outline"
                disabled={!!waking}
                onClick={() => wake(s)}
                icon={<Play size={15} />}
              />
            )}
          </div>
        ))
      )}
      {waking && <p className="mt-1 text-xs text-dim">Resuming… this can take a few seconds.</p>}
      {note && <p className="mt-1 text-xs text-acc">{note}</p>}
    </div>
  );
}

// a lodge phone, at the very end of a wolt's card: archive it. Two taps; the lodge stops its sessions and moves its
// folder aside whole. Nothing is deleted; the new-wolt sheet lists it under Archived wolts, to bring back.
function ArchiveWolt({ wolt, done }: { wolt: string; done: () => void }) {
  const [asking, setAsking] = useState(false),
    [busy, setBusy] = useState(false),
    [note, setNote] = useState("");
  const go = async () => {
    setBusy(true);
    setNote("");
    try {
      const r = await fetch("/api/wolts/archive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wolt }),
      });
      if (r.ok) {
        window.dispatchEvent(new Event("room:refresh"));
        return done();
      }
      setNote((await r.json().catch(() => ({}))).error || "The lodge couldn't archive it.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
    setBusy(false);
    setAsking(false);
  };
  return (
    <div className="mt-6 pt-3 border-t border-line">
      {!asking ? (
        <LinkButton tone="quiet" underline onClick={() => setAsking(true)}>
          Archive {wolt}
        </LinkButton>
      ) : (
        <>
          <p className="m-0 text-small text-dim">
            Archiving stops {wolt}'s sessions and takes it off the lodge. Its folder is kept whole and can be brought
            back from the new-wolt sheet, under Archived wolts.
          </p>
          <div className="mt-2 flex gap-2">
            <Button size="tool" tone="main" press="none" disabled={busy} onClick={go}>
              {busy ? "Archiving…" : `Archive ${wolt}`}
            </Button>
            <Button size="tool" tone="plain" press="none" disabled={busy} onClick={() => setAsking(false)}>
              Keep
            </Button>
          </div>
        </>
      )}
      {note && <p className="mt-2 mb-0 text-small text-acc">{note}</p>}
    </div>
  );
}

// a lodge phone: tap the session line under a chat's title. Who this chat talks to now, its terminal, a fresh
// session, and the wolt's other live sessions (tap one to talk to it instead)
export function SessionSheet({
  wolt,
  current,
  terminal,
  onTerminal,
  onPick,
  onNew,
  onClose,
}: {
  wolt: string;
  current: string;
  terminal?: string;
  onPick: (name: string) => void;
  onNew: () => void;
  onClose: () => void;
  onTerminal?: () => void; // given when this page can show the terminal itself: the button opens it here, not in the browser
}) {
  const termLook =
    "flex-none inline-flex items-center gap-1.5 h-9 px-3 rounded-lg border border-line bg-paper text-acc text-ui font-semibold no-underline";
  return (
    <Sheet label="Sessions" onClose={onClose} z="var(--z-index-sheet)" size="fit" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-[5px] rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">{wolt.toUpperCase()} · SESSIONS</b>
              <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-[calc(16px+env(safe-area-inset-bottom))]">
            <div className="rounded-xl border border-line bg-surface px-3 py-2.5">
              <div className="text-small text-dim">This chat talks to</div>
              <div className="flex items-center gap-2">
                <b className="flex-1 min-w-0 truncate font-mono text-chat text-acc" title={current}>
                  {current ? current.replace(`${wolt}-`, "").replace(/-[0-9a-f]{6}$/, "") : "the lodge's pick"}
                </b>
                {onTerminal ? (
                  <button type="button" onClick={onTerminal} className={`${termLook} cursor-pointer active:opacity-80`}>
                    <SquareTerminal size={16} />
                    Terminal
                  </button>
                ) : (
                  terminal && (
                    <a href={terminal} target="_blank" rel="noopener noreferrer" className={termLook}>
                      <SquareTerminal size={16} />
                      Terminal
                    </a>
                  )
                )}
              </div>
            </div>
            <Button
              tone="main"
              size="lg"
              press="none"
              icon={<Plus size={18} />}
              onClick={onNew}
              className="mt-2 w-full"
            >
              New session
            </Button>
            <Sessions wolt={wolt} pick={onPick} current={current} />
          </div>
        </>
      )}
    </Sheet>
  );
}

// a lodge phone, the wolt's card: what drives it (harness, model) and the ways in: its chat or a new one
export const HARNESS: Record<string, string> = {
  claude: "Claude Code",
  codex: "Codex",
  openai: "Codex",
  antigravity: "Antigravity",
  agy: "Antigravity",
  gemini: "Gemini",
  opencode: "OpenCode",
  hermes: "Hermes",
  pi: "Pi",
};
export const MODEL: Record<string, string> = { opus: "Opus", sonnet: "Sonnet", haiku: "Haiku", fable: "Fable" };
function WoltMore({
  w,
  color,
  onMessage,
  onNewChat,
}: {
  w: Wolt;
  color: string;
  onMessage?: (wolt: string) => void;
  onNewChat?: (wolt: string) => void;
}) {
  const harness = w.harness ? HARNESS[w.harness] || w.harness : "",
    model = w.model ? MODEL[w.model] || w.model : "";
  return (
    <>
      {(harness || model) && (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {harness && (
            <Chip title="harness">
              <i className="w-2 h-2 rounded-full" style={{ background: color }} />
              {harness}
            </Chip>
          )}
          {model && <Chip title="model">{model}</Chip>}
        </div>
      )}
      {(onMessage || onNewChat) && (
        <div className="mt-2">
          <Actions>
            {onMessage && (
              <Action main icon={<MessageCircle size={18} />} label="Message" onClick={() => onMessage(w.wolt)} />
            )}
            {onNewChat && <Action icon={<SquarePen size={18} />} label="New chat" onClick={() => onNewChat(w.wolt)} />}
          </Actions>
        </div>
      )}
    </>
  );
}

// a lodge phone, further down the wolt's card: what it says it is, and the lodge apps it keeps (from the tray's list)
const shortReach = (a: LodgeApp) => {
  const cf = a.cloudflare || a.shared;
  if (a.tailnet && cf) return a.shared ? "tailscale · public" : "tailscale · cf";
  if (a.tailnet) return "tailscale";
  if (cf) return a.shared ? "public" : "cloudflare";
  return "local";
};
let appsOnce: Promise<LodgeApp[]> | null = null;
let wolvesOnce: Promise<WolvesData | null> | null = null;
function WoltAbout({ w, onWolves }: { w: Wolt; onWolves?: (wolt: string) => void }) {
  const [apps, setApps] = useState<LodgeApp[]>([]);
  const [wolves, setWolves] = useState<WolfCron[]>([]);
  const [tz, setTz] = useState("");
  useEffect(() => {
    let on = true;
    const readApps = () => {
      appsOnce ||= fetch("/api/apps")
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((d) => d.apps || [])
        .catch(() => {
          appsOnce = null;
          return [];
        });
      appsOnce.then((all) => {
        if (on) setApps(all.filter((a) => a.keeper === w.wolt));
      });
    };
    readApps();
    // an app changed in the apps sheet (Tray.tsx): ask again
    const refresh = () => {
      appsOnce = null;
      readApps();
    };
    window.addEventListener("apps:refresh", refresh);
    wolvesOnce ||= fetchWolves().catch(() => null);
    wolvesOnce.then((d) => {
      if (!on || !d) return;
      setTz(d.tz);
      setWolves(d.crons.filter((c) => c.wolt === w.wolt));
    });
    return () => {
      on = false;
      window.removeEventListener("apps:refresh", refresh);
    };
  }, [w.wolt]);
  const about = (w.description || "").trim() || (w.role && !/ creature$/i.test(w.role) ? w.role : "");
  return (
    <>
      {about && (
        <Section title="Who they are">
          <p className="m-0 text-ui-lg border-l-[3px] border-acc pl-2.5">{about}</p>
        </Section>
      )}
      {apps.length > 0 && (
        <Section title="Keeps" aside={`${apps.length} app${apps.length === 1 ? "" : "s"}`}>
          {apps.map((a) => (
            <Row
              key={a.name}
              lead={<Dot state={a.running ? "awake" : "off"} />}
              title={
                <>
                  {a.emoji && <span className="mr-1">{a.emoji}</span>}
                  {a.name}
                </>
              }
              aside={`${a.running ? "up" : "down"} · ${shortReach(a)}`}
              onClick={canOpenApp(a) ? () => window.open(appLink(a), "_blank", "noopener") : undefined}
            />
          ))}
        </Section>
      )}
      {wolves.length > 0 && onWolves && (
        <Section
          title="Wolves"
          aside={
            <LinkButton tone="quiet" onClick={() => onWolves(w.wolt)}>
              See all
            </LinkButton>
          }
        >
          {wolves.slice(0, 3).map((c) => (
            <Row
              key={c.name}
              title={scheduleWords(c, tz)}
              line={c.error || c.prompt}
              aside={c.next_run ? friendlyWhen(c.next_run, tz) : c.at ? "already ran" : ""}
              onClick={() => onWolves(w.wolt)}
            />
          ))}
        </Section>
      )}
    </>
  );
}
