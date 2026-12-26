// A lodge phone's wolves: every scheduled wake-up, as a sheet. Classic's `/wolves`, in the kit (ui/README.md):
// see them grouped by wolt, run one now, remove it (with undo), and its recent runs; schedule or edit one in
// WolfForm. Owner's own lodge only (App.tsx only opens this when state.lodge).
import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, Pencil, Play, Plus, Trash2, X } from "lucide-react";
import { Sheet } from "./ui/Sheet";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Section } from "./ui/parts";
import type { Wolt } from "./room";
import { woltColor, voiceInk, ring } from "./Message";
import { woltAvatar } from "./sprites";
import { worn } from "./hats";
import { NightSliver } from "./Sky";
import { WolfForm, type WolfFormValue } from "./WolfForm";
import {
  addWolf,
  editWolf,
  fetchWolfFires,
  fetchWolves,
  fireWolf,
  fromPills,
  removeWolf,
  friendlyWhen,
  localEpoch,
  scheduleWords,
  toPills,
  type NotifyChannel,
  type WolfCron,
  type WolfFire,
} from "./wolf";

// title: left out for the list view, whose own band (WolvesHero) already names the sheet — the bar above it
// still holds the drag handle and the close button, just with nothing written on it.
function WolvesFrame({ title, onClose, children }: { title?: string; onClose: () => void; children: ReactNode }) {
  return (
    <Sheet label="Wolves" onClose={onClose} z="var(--z-index-sheet)" size="fit" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-1 rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">{title}</b>
              <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-5">{children}</div>
        </>
      )}
    </Sheet>
  );
}

const EMPTY_FORM = (wolt = ""): WolfFormValue => ({
  wolt,
  pills: { ...toPills({}), repeat: "daily" },
  prompt: "",
  notify: "",
});
const IDEAS: { emoji: string; label: string; fill: (v: WolfFormValue) => WolfFormValue }[] = [
  {
    emoji: "☀️",
    label: "A morning digest, every day at 8",
    fill: (v) => ({
      ...v,
      pills: { ...v.pills, repeat: "daily", time: "08:00" },
      prompt: "Write my morning digest: what happened overnight, and what's next today.",
    }),
  },
  {
    emoji: "📋",
    label: "A weekly review, Fridays at 4",
    fill: (v) => ({
      ...v,
      pills: { ...v.pills, repeat: "days", days: [5], time: "16:00" },
      prompt: "Write a weekly review of what we got done this week.",
    }),
  },
  {
    emoji: "⏰",
    label: "A reminder, tomorrow at 9",
    fill: (v) => ({ ...v, pills: { ...toPills({}), repeat: "once", time: "09:00" }, prompt: "Remind me to " }),
  },
];

// A short night band for the sheet's own header: the page's own sky, a moon, a few stars, and the wolf beside its
// name, not a blank bar over a list. Slim by design (TASK-wolves-love.md) — no pines, no fire, nothing moving.
function WolvesHero() {
  return (
    <div className="relative -mx-4 mb-2 px-4 flex flex-col justify-center overflow-hidden" style={{ height: 84 }}>
      <NightSliver height={84} />
      <div className="relative">
        <div className="flex items-center gap-2">
          <span className="text-heading leading-none">🐺</span>
          <h2 className="lodge-title text-heading m-0 text-white">Wolves</h2>
        </div>
        <p className="mt-0.5 mb-0 text-small text-white/75">
          A wolf wakes one of your wolts at a time you pick, and tells it what to do.
        </p>
      </div>
    </div>
  );
}

type Entry = WolfCron & { removed?: boolean; status?: string; err?: boolean };
type FireRow = WolfFire & { at: number }; // `at`: the instant it names, resolved once (fires' `ts` is lodge-local, not an instant)
type Mode = { kind: "list" } | { kind: "new"; fill?: WolfFormValue } | { kind: "edit"; wolt: string; name: string };

export function WolvesSheet({
  wolts,
  channels: fallbackChannels,
  onClose,
  focusWolt,
}: {
  wolts: Wolt[];
  channels?: NotifyChannel[]; // used only until the lodge answers; its own list then wins
  onClose: () => void;
  focusWolt?: string;
}) {
  const [tz, setTz] = useState("");
  const [channels, setChannels] = useState<NotifyChannel[]>(fallbackChannels || []);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [err, setErr] = useState(false);
  const [fires, setFires] = useState<FireRow[]>([]);
  const [mode, setMode] = useState<Mode>({ kind: "list" });
  const [running, setRunning] = useState<Entry | null>(null); // the "Run now?" confirm
  const [pending, setPending] = useState(false);
  const [formError, setFormError] = useState("");

  // Loaded once: after that, every change (add, edit, remove, undo, run) updates `entries`/`fires` in place, so a
  // removed row's "Undo" stays up, the way classic's page (which never re-fetches) does.
  useEffect(() => {
    Promise.all([fetchWolves(), fetchWolfFires(50)]).then(([d, f]) => {
      if (!d) return void setErr(true);
      setTz(d.tz);
      setChannels(d.channels);
      setEntries(d.crons);
      if (f) setFires(f.map((r) => ({ ...r, at: localEpoch(r.ts, d.tz) })));
    });
  }, []);

  const runsFor = (e: Entry) => fires.filter((f) => f.wolt === e.wolt && f.name === e.name);
  const patch = (wolt: string, name: string, next: Partial<Entry>) =>
    setEntries((all) => (all || []).map((e) => (e.wolt === wolt && e.name === name ? { ...e, ...next } : e)));

  const run = async (e: Entry) => {
    setRunning(null);
    patch(e.wolt, e.name, { status: "", err: false });
    const r = await fireWolf(e.wolt, e.name);
    if (r.ok) {
      setFires((f) => [
        { wolt: e.wolt, name: e.name, ts: "", at: Date.now(), link: r.url || null, manual: true },
        ...f,
      ]);
      patch(e.wolt, e.name, { status: "", err: false });
    } else patch(e.wolt, e.name, { status: r.error || "The lodge couldn't run it.", err: true });
  };
  const remove = async (e: Entry) => {
    const r = await removeWolf(e.wolt, e.name);
    if (r.ok) patch(e.wolt, e.name, { removed: true, status: "", err: false });
    else patch(e.wolt, e.name, { status: r.error || "The lodge couldn't remove it.", err: true });
  };
  const undo = async (e: Entry) => {
    const body = {
      schedule: e.schedule || undefined,
      at: e.at || undefined,
      prompt: e.prompt,
      notify: (e.notify || "") as NotifyChannel | "",
    };
    const r = await addWolf(e.wolt, body, e.name);
    if (r.ok) patch(e.wolt, e.name, { removed: false, status: "", err: false });
    else patch(e.wolt, e.name, { status: r.error || "Could not bring it back.", err: true });
  };

  const submit = async (v: WolfFormValue) => {
    setPending(true);
    setFormError("");
    const body = { ...fromPills(v.pills), prompt: v.prompt.trim(), notify: v.notify };
    const r =
      mode.kind === "edit"
        ? await editWolf(mode.wolt, mode.name, body, v.wolt !== mode.wolt ? v.wolt : undefined)
        : await addWolf(v.wolt, body);
    setPending(false);
    if (!r.ok || !r.cron) return void setFormError(r.error || "The lodge couldn't save it.");
    const cron = r.cron;
    setEntries((all) => {
      const list = all || [];
      if (mode.kind !== "edit") return [...list, cron];
      if (v.wolt === mode.wolt) return list.map((e) => (e.wolt === mode.wolt && e.name === mode.name ? cron : e));
      return [...list.filter((e) => !(e.wolt === mode.wolt && e.name === mode.name)), cron];
    });
    setMode({ kind: "list" });
  };

  if (err) {
    return (
      <WolvesFrame title="LODGE · WOLVES" onClose={onClose}>
        <p className="text-ui text-dim">The lodge isn't answering.</p>
      </WolvesFrame>
    );
  }
  if (!entries) {
    return (
      <WolvesFrame title="LODGE · WOLVES" onClose={onClose}>
        <p className="text-ui text-dim">…</p>
      </WolvesFrame>
    );
  }

  if (mode.kind === "new" || mode.kind === "edit") {
    const editing = mode.kind === "edit" ? entries.find((e) => e.wolt === mode.wolt && e.name === mode.name) : null;
    const initial =
      mode.kind === "new"
        ? mode.fill || EMPTY_FORM(focusWolt)
        : editing && {
            wolt: editing.wolt,
            pills: toPills(editing),
            prompt: editing.prompt,
            notify: editing.notify || ("" as const),
          };
    if (!initial) return null; // the one being edited vanished under us (removed elsewhere); the list shows that
    return (
      <WolvesFrame title="LODGE · WOLVES" onClose={onClose}>
        <WolfForm
          title={mode.kind === "edit" ? "Edit this wolf" : "Schedule a wolf"}
          wolts={wolts}
          channels={channels}
          initial={initial}
          submitLabel={mode.kind === "edit" ? "Save" : "Add"}
          pending={pending}
          error={formError}
          onCancel={() => {
            setFormError("");
            setMode({ kind: "list" });
          }}
          onSubmit={submit}
        />
      </WolvesFrame>
    );
  }

  const shown = (focusWolt ? entries.filter((e) => e.wolt === focusWolt) : entries).filter(
    (e) => !e.removed || e.status,
  );
  const groups = [...new Set(shown.map((e) => e.wolt))];

  return (
    <WolvesFrame onClose={onClose}>
      {focusWolt && (
        <LinkButton tone="quiet" onClick={onClose} icon={<ChevronLeft size={16} />} className="mt-1">
          Back
        </LinkButton>
      )}
      <WolvesHero />
      {!shown.length ? (
        <div className="py-2 text-center">
          <p className="mt-1 mb-3 text-ui text-dim">Nothing scheduled yet.</p>
          <Button tone="main" size="lg" onClick={() => setMode({ kind: "new" })}>
            Schedule a wolf
          </Button>
          <div className="mt-3 flex flex-col gap-1.5 items-stretch">
            {IDEAS.map((idea) => (
              <Button
                key={idea.label}
                tone="quiet"
                size="sm"
                onClick={() => setMode({ kind: "new", fill: idea.fill(EMPTY_FORM(focusWolt)) })}
              >
                {idea.emoji} {idea.label}
              </Button>
            ))}
          </div>
        </div>
      ) : (
        <>
          <div className="flex justify-end mt-1 mb-1">
            <Button tone="main" size="sm" icon={<Plus size={15} />} onClick={() => setMode({ kind: "new" })}>
              Schedule a wolf
            </Button>
          </div>
          {groups.map((wolt) => {
            const rows = shown
              .filter((e) => e.wolt === wolt)
              .map((e) => (
                <WolfRow
                  key={e.name}
                  e={e}
                  wolts={wolts}
                  tz={tz}
                  runs={runsFor(e)}
                  onRun={() => setRunning(e)}
                  onEdit={() => setMode({ kind: "edit", wolt: e.wolt, name: e.name })}
                  onRemove={() => remove(e)}
                  onUndo={() => undo(e)}
                />
              ));
            return focusWolt ? (
              <div key={wolt}>{rows}</div>
            ) : (
              <Section key={wolt} title={<span style={{ color: voiceInk(woltColor(wolt, wolts)) }}>{wolt}</span>}>
                {rows}
              </Section>
            );
          })}
        </>
      )}
      {running && (
        <Dialog label="Run now?" onClose={() => setRunning(null)} className="w-full max-w-sm m-2">
          <div className="text-ui text-dim">Run {running.wolt}'s wolf now?</div>
          <div className="mt-1 text-lead font-semibold whitespace-pre-wrap break-words max-h-64 overflow-auto">
            {running.prompt}
          </div>
          <div className="flex gap-2 mt-3.5">
            <Button press="none" size="lg" onClick={() => setRunning(null)} className="flex-1">
              Cancel
            </Button>
            <Button press="none" size="lg" tone="main" onClick={() => run(running)} className="flex-1">
              Run now
            </Button>
          </div>
        </Dialog>
      )}
    </WolvesFrame>
  );
}

function WolfRow({
  e,
  wolts,
  tz,
  runs,
  onRun,
  onEdit,
  onRemove,
  onUndo,
}: {
  e: Entry;
  wolts: Wolt[];
  tz: string;
  runs: FireRow[];
  onRun: () => void;
  onEdit: () => void;
  onRemove: () => void;
  onUndo: () => void;
}) {
  if (e.removed) {
    return (
      <div className="rounded-2xl border border-line bg-surface p-3 mb-2 text-small text-dim">
        Removed {e.wolt}'s wolf.{" "}
        <LinkButton tone="warm" onClick={onUndo}>
          Undo
        </LinkButton>
      </div>
    );
  }
  const color = woltColor(e.wolt, wolts);
  const creature = wolts.find((w) => w.wolt === e.wolt)?.creature || "raccoon";
  const next = e.error
    ? `⚠ ${e.error}`
    : e.at
      ? e.next_run
        ? `Runs ${friendlyWhen(e.next_run, tz)}`
        : "Already ran"
      : e.next_run
        ? `Next: ${friendlyWhen(e.next_run, tz)}`
        : "";
  const ping = e.notify ? `pings ${e.notify === "telegram" ? "Telegram" : "Slack"}` : "";
  const meta = [next, ping].filter(Boolean).join(" · ");
  return (
    <div className="rounded-2xl border border-line bg-surface p-3 mb-2">
      <div className="flex items-center gap-2">
        <img
          src={woltAvatar(creature, ring(color), worn.wolts[e.wolt])}
          alt=""
          className="pixel block w-7 h-7 flex-none"
        />
        <div className="min-w-0 truncate font-mono text-ui-lg font-semibold">{scheduleWords(e, tz)}</div>
      </div>
      {e.prompt && (
        <div className="mt-1.5 border-l-2 pl-2 text-small italic text-ink line-clamp-2" style={{ borderColor: color }}>
          {e.prompt}
        </div>
      )}
      <div className="flex items-center justify-between mt-2 gap-2">
        <span className={`text-meta font-mono ${e.error ? "text-acc" : "text-dim"}`}>{meta}</span>
        <div className="flex gap-1.5 flex-none">
          <IconButton size="sm" tone="accent" label="Run now" icon={<Play size={15} />} onClick={onRun} />
          <IconButton size="sm" tone="plain" label="Edit this wolf" icon={<Pencil size={15} />} onClick={onEdit} />
          <IconButton size="sm" tone="plain" label="Remove this wolf" icon={<Trash2 size={15} />} onClick={onRemove} />
        </div>
      </div>
      {e.status && <p className={`mt-1 mb-0 text-small ${e.err ? "text-acc" : "text-dim"}`}>{e.status}</p>}
      {runs.length > 0 && (
        <details className="mt-1.5">
          <summary className="text-meta font-mono text-dim cursor-pointer">Recent runs · {runs.length}</summary>
          {runs.slice(0, 5).map((r) => (
            <div key={r.at} className="flex items-center justify-between mt-1 text-meta font-mono text-dim">
              <span>
                {friendlyWhen(r.at, tz)}
                {r.manual && <small> · by hand</small>}
              </span>
              {r.link ? (
                <a href={r.link} target="_blank" rel="noopener noreferrer" className="text-acc">
                  open session
                </a>
              ) : (
                <span>no session</span>
              )}
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
