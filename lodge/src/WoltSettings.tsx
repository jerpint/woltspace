// A lodge phone, a wolt's card: its owner renames it, and changes what drives it (engine, model); below that, the
// wolt's boot memory, read-only. Both only show for a wolt you may change (Profile.tsx checks `mayWolt`).
import { useEffect, useState } from "react";
import { Section } from "./ui/parts";
import { Button } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Pill } from "./ui/Pill";
import { EngineIcon } from "./ui/EngineIcon";
import { Markdown } from "./Markdown";
import type { Wolt } from "./room";
import {
  fetchHarnesses,
  fetchWoltMemory,
  saveWoltSettings,
  type Harness,
  type WoltMemory as WoltMemoryData,
  type WoltSettingsPatch,
} from "./tend";

const NO_NAMES = new Set<string>();
const field =
  "min-w-0 h-9 px-3 rounded-field border border-line bg-surface text-note text-ink outline-none focus:border-acc";
const label = "block text-small text-dim mb-1";
const TIERS = ["raccoon", "beaver", "otter"] as const;

// Switching engines isn't a tap to shrug off on a phone: it changes what the wolt thinks with. Changing a model is
// lighter (the engine stays the same) and applies directly, as it always did.
function EngineConfirm({
  wolt,
  harness,
  busy,
  onCancel,
  onConfirm,
}: {
  wolt: string;
  harness: Harness;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog label="Change the engine?" onClose={onCancel} className="w-full max-w-sm m-2">
      <div className="text-lead font-semibold">
        Run {wolt} on {harness.label}
        {harness.experimental ? " (experimental)" : ""}?
      </div>
      <div className="mt-1 text-ui text-dim">Applies from its next session.</div>
      <div className="flex gap-2 mt-3.5">
        <Button press="none" size="lg" onClick={onCancel} className="flex-1">
          Cancel
        </Button>
        <Button press="none" size="lg" tone="main" disabled={busy} onClick={onConfirm} className="flex-1">
          Run
        </Button>
      </div>
    </Dialog>
  );
}

// Mount this with `key={w.wolt}` (Profile.tsx does): a fresh wolt starts fresh state, with no effect needed to
// reset it, and a rename you typed stays in the box even after the lodge echoes the display name back.
export function WoltSettings({ w }: { w: Wolt }) {
  const [name, setName] = useState(w.display_name || w.wolt);
  const [picker, setPicker] = useState<{ default: string; harnesses: Harness[] } | null>(null);
  const [freeform, setFreeform] = useState(w.model || "");
  const [confirmHarness, setConfirmHarness] = useState<Harness | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let on = true;
    fetchHarnesses().then((d) => on && setPicker(d));
    return () => {
      on = false;
    };
  }, []);
  const harness = w.harness || picker?.default || "";
  const chosen = picker?.harnesses.find((h) => h.id === harness);
  const tier = (TIERS as readonly string[]).includes(w.creature) ? (w.creature as (typeof TIERS)[number]) : undefined;
  const pinned = w.model || "";
  // unpinned: what the lodge would actually run (its per-tier default for this engine), honestly — not guessed when
  // the picker can't say (an unknown tier, or a harness the picker never named a default for)
  const defaultModel = !pinned && tier ? chosen?.models?.[tier] : undefined;
  const defaultInCatalog = !!defaultModel && !!chosen?.catalog.some((m) => m.id === defaultModel);
  async function apply(patch: WoltSettingsPatch, applied: string) {
    setBusy(true);
    const r = await saveWoltSettings(w.wolt, patch);
    setBusy(false);
    if ("error" in r) setNote(r.error);
    else {
      setNote(r.note || applied);
      window.dispatchEvent(new Event("room:refresh")); // the room's own wolt list carries the change next
    }
  }
  return (
    <Section title="Settings">
      <span className={label}>Name</span>
      <form
        className="flex gap-2 mb-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) apply({ display_name: name.trim() === w.wolt ? "" : name.trim() }, "Renamed.");
        }}
      >
        <input
          value={name}
          maxLength={40}
          onChange={(e) => setName(e.target.value)}
          aria-label="Name"
          autoComplete="off"
          className={`flex-1 ${field}`}
        />
        <Button type="submit" size="sm" tone="main" disabled={busy || !name.trim()}>
          Rename
        </Button>
      </form>
      <p className="text-label text-dim mb-3">Folder and address stay {w.wolt}.</p>
      {picker === null ? (
        <p className="text-small text-dim">…</p>
      ) : (
        <>
          <span className={label}>Engine</span>
          <div className="flex flex-wrap gap-1.5 mb-2">
            {picker.harnesses.map((h) => (
              <Pill
                key={h.id}
                icon={<EngineIcon h={h} />}
                on={h.id === harness}
                disabled={busy}
                onClick={() => h.id !== harness && setConfirmHarness(h)}
              >
                {h.label}
                {h.experimental ? " · experimental" : ""}
              </Pill>
            ))}
          </div>
          {chosen && chosen.catalog.length > 0 && (
            <>
              <span className={label}>Model</span>
              <div className="flex flex-wrap gap-1.5 mb-2">
                {chosen.catalog.map((m) => {
                  const isDefault = defaultInCatalog && defaultModel === m.id;
                  return (
                    <Pill
                      key={m.id}
                      on={pinned === m.id || isDefault}
                      disabled={busy}
                      onClick={() => apply({ model: m.id }, "Applies from the next session.")}
                    >
                      {m.label}
                      {isDefault ? " · lodge default" : ""}
                    </Pill>
                  );
                })}
              </div>
            </>
          )}
          {!pinned && defaultModel && !defaultInCatalog && (
            <p className="text-label text-dim mb-2">
              Model: <span className="text-ink">{defaultModel}</span> · lodge default
            </p>
          )}
          {!pinned && !defaultModel && <p className="text-label text-dim mb-2">Model: lodge default</p>}
          {chosen?.freeform_model && (
            <form
              className="flex gap-2 mb-2"
              onSubmit={(e) => {
                e.preventDefault();
                if (freeform.trim()) apply({ model: freeform.trim() }, "Applies from the next session.");
              }}
            >
              <input
                value={freeform}
                maxLength={160}
                onChange={(e) => setFreeform(e.target.value)}
                placeholder="provider/model"
                aria-label="Custom provider/model"
                autoComplete="off"
                className={`flex-1 ${field}`}
              />
              <Button type="submit" size="sm" tone="plain" disabled={busy || !freeform.trim()}>
                Save model
              </Button>
            </form>
          )}
          <p className="text-label text-dim">Effort and other engine settings: ask your wolt.</p>
        </>
      )}
      {note && <p className="mt-1 text-label text-dim">{note}</p>}
      {confirmHarness && (
        <EngineConfirm
          wolt={w.wolt}
          harness={confirmHarness}
          busy={busy}
          onCancel={() => setConfirmHarness(null)}
          onConfirm={() => {
            const h = confirmHarness;
            setConfirmHarness(null);
            apply({ harness: h.id }, "Applies from the next session.");
          }}
        />
      )}
    </Section>
  );
}

function MemoryPart({ title, text, note }: { title: string; text: string; note?: string }) {
  return (
    <details className="border-b border-line last:border-0 py-2">
      <summary className="font-mono text-note font-semibold cursor-pointer">
        {title}
        {note ? <span className="ml-1.5 text-label text-dim font-normal">{note}</span> : null}
      </summary>
      <div className="mt-2 text-ui-lg">
        {text.trim() ? <Markdown text={text} names={NO_NAMES} /> : <span className="text-dim">_empty_</span>}
      </div>
    </details>
  );
}

export function WoltMemory({ w }: { w: Wolt }) {
  const [mem, setMem] = useState<WoltMemoryData | null | false>(null);
  useEffect(() => {
    let on = true;
    setMem(null);
    fetchWoltMemory(w.wolt).then((d) => on && setMem(d ?? false));
    return () => {
      on = false;
    };
  }, [w.wolt]);
  return (
    <Section title="Memory">
      {mem === null ? (
        <p className="text-small text-dim">…</p>
      ) : mem === false ? (
        <p className="text-small text-dim">Can't reach its memory right now.</p>
      ) : (
        <>
          <MemoryPart title="Identity" text={mem.identity.replace(/^# .*\n+/, "")} />
          <MemoryPart
            title="Context"
            text={mem.context}
            note={mem.context_lines ? `${mem.context_lines} line${mem.context_lines === 1 ? "" : "s"}` : undefined}
          />
          <MemoryPart
            title="Learnings"
            text={mem.learnings}
            note={
              mem.learnings_lines ? `${mem.learnings_lines} line${mem.learnings_lines === 1 ? "" : "s"}` : undefined
            }
          />
          <MemoryPart
            title="Archive"
            text={mem.archive.join("\n")}
            note={mem.archive.length ? `${mem.archive.length} file${mem.archive.length === 1 ? "" : "s"}` : undefined}
          />
        </>
      )}
    </Section>
  );
}
