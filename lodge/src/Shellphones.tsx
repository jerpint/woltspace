import { useEffect, useRef, useState } from "react";
import { shellphone, type Wolt } from "./room";
import { Button } from "./ui/Button";

type Room = { slug: string; name: string; agents: { name: string; status: string }[] };
type Line = { id: string; text: string; who: string; files: number; reply?: string };
type List = { rooms: Room[]; enabled: boolean };
type Guest = { id: string; blocked: boolean };
const field = "w-full min-w-0 rounded-control border border-line bg-surface p-3 text-ink";
const card = "rounded-card bg-surface border border-line p-4 space-y-3";
const actions = "flex flex-wrap items-center gap-2";
const errorText = (e: unknown) => (e instanceof Error ? e.message : "Connection lost");

export function Shellphones({ wolts }: { wolts: Wolt[] }) {
  const [list, setList] = useState<List>();
  const [room, setRoom] = useState<Room>();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  function load() {
    setError("");
    shellphone<List>("list")
      .then(setList)
      .catch((e) => setError(errorText(e)));
  }
  useEffect(load, []);
  if (room)
    return (
      <RoomView
        key={room.slug}
        initial={room}
        enabled={!!list?.enabled}
        wolts={wolts}
        close={() => {
          setRoom(undefined);
          load();
        }}
      />
    );
  return (
    <section className="mx-auto max-w-xl space-y-4 text-ink">
      <h1 className="lodge-title text-3xl">Shellphones</h1>
      <p className="text-dim">Shared rooms for guests and wolts. Private Lodge chats stay separate.</p>
      {error && (
        <div role="alert">
          {error} <Button onClick={load}>Refresh</Button>
        </div>
      )}
      {list && (
        <>
          <form
            className={card}
            onSubmit={async (e) => {
              e.preventDefault();
              if (!name.trim() || busy) return;
              setBusy(true);
              setError("");
              try {
                setRoom(await shellphone<Room>("create", undefined, { name }));
                setName("");
              } catch (e) {
                setError(errorText(e));
              } finally {
                setBusy(false);
              }
            }}
          >
            <input
              className={field}
              aria-label="Room name"
              placeholder="Room name"
              value={name}
              maxLength={48}
              onChange={(e) => setName(e.target.value)}
            />
            <Button type="submit" tone="main" disabled={busy || !name.trim()}>
              New Shellphone
            </Button>
          </form>
          {list.rooms.map((r) => (
            <div className={card} key={r.slug}>
              <h2 className="font-bold break-words">{r.name}</h2>
              <div className="text-dim">
                {r.agents.map((a) => `${a.name} · ${a.status}`).join(", ") || "No wolts connected"}
              </div>
              <Button disabled={busy} onClick={() => setRoom(r)}>
                Open room
              </Button>
              {r.agents.length > 0 && (
                <Button
                  tone="warm"
                  onClick={() =>
                    shellphone("stop-all", r.slug)
                      .then(load)
                      .catch(() => setError("Stop unconfirmed. Reconnect to the Lodge and try again."))
                  }
                >
                  Stop all
                </Button>
              )}
            </div>
          ))}
        </>
      )}
    </section>
  );
}

function RoomView({
  initial,
  enabled,
  wolts,
  close,
}: {
  initial: Room;
  enabled: boolean;
  wolts: Wolt[];
  close: () => void;
}) {
  const [room, setRoom] = useState(initial);
  const [lines, setLines] = useState<Line[]>([]);
  const [guests, setGuests] = useState<Guest[]>([]);
  const [people, setPeople] = useState(false);
  const [pick, setPick] = useState<string>();
  const [link, setLink] = useState("");
  const [draft, setDraft] = useState("");
  const [reply, setReply] = useState<Line>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [offline, setOffline] = useState(false);
  const [version, bump] = useState(0);
  const log = useRef<HTMLDivElement>(null);
  const offset = useRef("");
  const slug = initial.slug;
  // biome-ignore lint/correctness/useExhaustiveDependencies: restart immediately after a successful write
  useEffect(() => {
    let done = false;
    let timer = 0;
    async function refresh() {
      try {
        if (document.hidden) return;
        const data = await shellphone<Room & { messages: Line[]; offset: string }>("read", slug, {
          offset: offset.current,
        });
        if (done) return;
        setOffline(false);
        setRoom(data);
        if (data.offset) offset.current = data.offset;
        if (data.messages.length) {
          const el = log.current;
          const follow = !el || el.scrollHeight - el.scrollTop - el.clientHeight < 60;
          setLines((old) => Array.from(new Map([...old, ...data.messages].map((m) => [m.id, m])).values()));
          if (follow)
            requestAnimationFrame(() => {
              if (el) el.scrollTop = el.scrollHeight;
            });
        }
      } catch {
        if (!done) setOffline(true);
      } finally {
        if (!done) timer = window.setTimeout(refresh, 5000);
      }
    }
    refresh();
    return () => {
      done = true;
      clearTimeout(timer);
    };
  }, [slug, version]);
  useEffect(() => {
    if (!link) return;
    const timer = window.setTimeout(() => setLink(""), 890000);
    return () => clearTimeout(timer);
  }, [link]);
  async function run(task: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await task();
      bump((v) => v + 1);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function stop(name?: string) {
    try {
      setRoom(await shellphone<Room>(name ? "remove" : "stop-all", slug, name ? { name } : {}));
      setError("");
      bump((v) => v + 1);
    } catch {
      setError("Stop unconfirmed. Reconnect to the Lodge and try again.");
    }
  }
  function change(action: string, name: string) {
    run(async () => {
      setRoom(await shellphone<Room>(action, slug, { name }));
      setPick(undefined);
    });
  }
  return (
    <section className="mx-auto max-w-xl space-y-3 text-ink pb-6">
      <Button disabled={busy} onClick={close}>
        ← Shellphones
      </Button>
      <h1 className="lodge-title text-3xl break-words">{room.name}</h1>
      {room.agents.length > 0 && (
        <div className={card}>
          <div className={actions}>
            <strong>Text-only stand-ins</strong>
            <Button tone="warm" onClick={() => stop()}>
              Stop all
            </Button>
          </div>
          {room.agents.map((a) => (
            <div className={actions} key={a.name}>
              <strong>@{a.name}</strong> {a.status}
              {!a.status.startsWith("Stopped") && <Button onClick={() => stop(a.name)}>Stop listening</Button>}
            </div>
          ))}
        </div>
      )}
      <p className="text-dim">Shared · Guests can read all messages and replies.</p>
      <div className={actions}>
        <Button
          tone="main"
          disabled={busy}
          onClick={() => run(async () => setLink((await shellphone<{ link: string }>("invite", slug)).link))}
        >
          Invite
        </Button>
        <Button
          disabled={busy}
          onClick={() =>
            people
              ? setPeople(false)
              : run(async () => {
                  setGuests((await shellphone<{ guests: Guest[] }>("people", slug)).guests);
                  setPeople(true);
                })
          }
        >
          {people ? "Hide people" : "People"}
        </Button>
        <Button disabled={busy} onClick={() => setPick(pick === undefined ? "" : undefined)}>
          Add wolt
        </Button>
      </div>
      {error && <p role="alert">{error}</p>}
      {offline && <p role="status">Connection lost. Retrying…</p>}
      {link && (
        <div className={card}>
          <p>One guest · expires in 15 minutes. Anyone with this link can claim it first.</p>
          <div className={actions}>
            {typeof navigator.share === "function" && (
              <Button
                onClick={() =>
                  navigator
                    .share({ url: link })
                    .catch(() => setError("Sharing cancelled. You can copy the link instead."))
                }
              >
                Share link
              </Button>
            )}
            <Button
              onClick={() =>
                navigator.clipboard
                  .writeText(link)
                  .then(() => setLink(""))
                  .catch(() => setError("Clipboard unavailable."))
              }
            >
              Copy guest link
            </Button>
            <Button onClick={() => setLink("")}>Hide</Button>
          </div>
        </div>
      )}
      {pick !== undefined && (
        <div className={card}>
          {!enabled ? (
            <p>Room replies need a configured text model. Private sessions cannot be used here.</p>
          ) : (
            <>
              <select
                className={field}
                value={pick}
                aria-label="Choose a wolt"
                onChange={(e) => setPick(e.target.value)}
              >
                <option value="">Choose a wolt</option>
                {wolts
                  .filter((w) => !room.agents.some((a) => a.name === w.wolt))
                  .map((w) => (
                    <option key={w.wolt} value={w.wolt}>
                      {w.wolt}
                    </option>
                  ))}
              </select>
              {pick && (
                <>
                  <p>
                    Anyone here can mention @{pick}. This stand-in uses only its name and creature. Each mention sends
                    that message to OpenAI. No tools or private memory. It can read this room’s history.
                  </p>
                  <Button disabled={busy} tone="main" onClick={() => change("add", pick)}>
                    Confirm @{pick}
                  </Button>
                </>
              )}
            </>
          )}
        </div>
      )}
      {people && (
        <div className={card}>
          <strong>Guests</strong>
          {!guests.length && <p>No guests yet</p>}
          {guests.map((g) => (
            <div className={actions} key={g.id}>
              Guest {g.id.slice(0, 6)}
              {g.blocked ? (
                "Blocked"
              ) : (
                <Button
                  disabled={busy}
                  onClick={() =>
                    run(async () =>
                      setGuests((await shellphone<{ guests: Guest[] }>("guest-remove", slug, { id: g.id })).guests),
                    )
                  }
                >
                  Remove guest
                </Button>
              )}
            </div>
          ))}
        </div>
      )}
      <div role="log" ref={log} className="max-h-80 overflow-y-auto space-y-3" aria-label="Shared messages">
        {lines.map((m) => (
          <article className={card} key={m.id}>
            <strong>{m.who}</strong>
            {m.reply && (
              <div className="truncate text-dim">
                ↳ {lines.find((x) => x.id === m.reply)?.text || "Earlier message"}
              </div>
            )}
            <p className="whitespace-pre-wrap break-words">{m.text}</p>
            {m.files > 0 && <p>{m.files} attachment(s) in Shellphone</p>}
            <Button size="sm" onClick={() => setReply(m)}>
              Reply
            </Button>
          </article>
        ))}
      </div>
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (draft.trim())
            run(async () => {
              await shellphone("send", slug, { text: draft, reply: reply?.reply || reply?.id || "" });
              setDraft("");
              setReply(undefined);
            });
        }}
      >
        {reply && (
          <div>
            <p className="truncate">
              Replying to {reply.who} · {reply.text}
            </p>
            <Button onClick={() => setReply(undefined)}>Cancel reply</Button>
          </div>
        )}
        <textarea
          className={field}
          aria-label="Shared message"
          placeholder="Message everyone"
          maxLength={2000}
          disabled={busy}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
        />
        <Button type="submit" tone="main" disabled={!draft.trim() || busy}>
          Send to room
        </Button>
      </form>
    </section>
  );
}
