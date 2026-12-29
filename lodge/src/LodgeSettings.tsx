// A lodge phone: the lodge's own settings, in a sheet. The default engine, the model each size of wolt starts on,
// how long an idle session stays up, and the lodge's flags, to read. Each choice saves as it is made. The calls are
// in tend.ts; a wolt's own settings are on its card (WoltSettings.tsx).
import { useEffect, useState } from "react";
import { Palette, X } from "lucide-react";
import { Section } from "./ui/parts";
import { Button, IconButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { EngineIcon } from "./ui/EngineIcon";
import { Grabber, Sheet } from "./ui/Sheet";
import { LodgeConnectors } from "./LodgeConnectors";
import type { Wolt } from "./room";
import { THEMES, useTheme } from "./themes";
import { fetchLodgeSettings, saveLodgeSetting, type LodgeSettingsData, type LodgeSettingsPatch } from "./tend";

const field =
  "min-w-0 h-9 px-3 rounded-field border border-line bg-surface text-note text-ink outline-none focus:border-acc";
const help = "text-label text-dim mb-2";
const SIZES = [
  ["raccoon", "Raccoon", "thinker"],
  ["beaver", "Beaver", "builder"],
  ["otter", "Otter", "quick"],
] as const;
const HOUR = 3600;
const IDLE: [number | null, string][] = [
  [null, "Never"],
  [HOUR, "1 hour"],
  [4 * HOUR, "4 hours"],
  [12 * HOUR, "12 hours"],
  [24 * HOUR, "1 day"],
];
// 172800 -> "2 days", 7200 -> "2 hours"
export const idleWords = (seconds: number) => {
  const days = seconds / (24 * HOUR),
    n = Number.isInteger(days) ? days : seconds / HOUR,
    unit = Number.isInteger(days) ? "day" : "hour";
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
};

// a wolt can walk you through a connector's setup: the lodge's wolts, and how to start a chat with one
type Asking = { wolts?: Wolt[]; onAsk?: (wolt: string, text: string) => void };
// the colours have their own window (ThemeWindow.tsx): it shows them on the page itself, so this sheet makes way
type Colours = { onColours?: () => void };

// the sheet's own part: what it reads from the lodge and the choices on it
export function LodgeSettingsBody({ wolts, onAsk, onColours }: Asking & Colours = {}) {
  const worn = useTheme();
  const [data, setData] = useState<LodgeSettingsData | null | false>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [custom, setCustom] = useState(false);
  const [amount, setAmount] = useState("");
  const [unit, setUnit] = useState(HOUR);
  useEffect(() => {
    let on = true;
    fetchLodgeSettings().then((d) => on && setData(d ?? false));
    return () => {
      on = false;
    };
  }, []);
  // a change is kept only once the lodge has taken it: then the sheet reads the lodge's own values again
  async function apply(patch: LodgeSettingsPatch, saved: string) {
    setBusy(true);
    const r = await saveLodgeSetting(patch);
    if ("error" in r) setNote(r.error);
    else {
      const fresh = await fetchLodgeSettings();
      if (fresh) setData(fresh);
      setNote(saved);
    }
    setBusy(false);
    return !("error" in r);
  }
  const idle = data ? data.idle_timeout_seconds : null;
  const seconds = Number(amount) * unit;
  const customOk = Number.isInteger(Number(amount)) && Number(amount) >= 1 && seconds <= 8760 * HOUR;
  return (
    <div className="px-4 pb-6">
      {onColours && (
        <Section title="Colours" aside="this device">
          <p className={help}>A theme, or colours of your own. Each has a light and a dark version.</p>
          <Pill size="lg" icon={<Palette size={16} className="text-acc" />} onClick={onColours}>
            {THEMES.find((t) => t.id === worn)?.name || "your own"}
          </Pill>
        </Section>
      )}
      {data === null ? (
        <p className="mt-4 text-small text-dim">…</p>
      ) : data === false ? (
        <p className="mt-4 text-small text-dim">Can't reach the lodge's settings right now.</p>
      ) : (
        <>
          <p role="status" className="mt-3 min-h-4 text-label text-dim">
            {note}
          </p>
          <Section title="Default engine" aside="new sessions">
            <p className={help}>
              What a wolt runs on when it has no engine of its own. Sessions already running keep theirs.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {data.harnesses.map((h) => (
                <Pill
                  key={h.id}
                  size="lg"
                  icon={<EngineIcon h={h} />}
                  on={h.id === data.default}
                  disabled={busy}
                  onClick={() =>
                    h.id !== data.default && apply({ harness: h.id }, `${h.label} is now the lodge default.`)
                  }
                >
                  {h.label}
                  {h.experimental ? " · experimental" : ""}
                </Pill>
              ))}
            </div>
          </Section>
          <Section title="Default models" aside="new sessions">
            <p className={help}>The model a wolt gets for each working style. A wolt with its own model keeps it.</p>
            {data.harnesses
              .filter((h) => h.tier_picker && h.catalog.length > 0)
              .map((h) => (
                <div key={h.id} className="mb-3">
                  <div className="mb-1 font-mono text-note font-semibold">{h.label}</div>
                  {SIZES.map(([size, title, pace]) => {
                    const current = h.models[size] || "";
                    return (
                      <label key={size} className="flex items-center gap-2 py-1">
                        <span className="flex-1 min-w-0 text-note">
                          {title} <span className="text-label text-dim">{pace}</span>
                        </span>
                        <select
                          value={current}
                          disabled={busy}
                          aria-label={`${h.label}, ${title}`}
                          onChange={(e) => {
                            const model = e.target.value,
                              chosen = h.catalog.find((m) => m.id === model)?.label || model;
                            apply(
                              { tier: { harness: h.id, size, model } },
                              `${h.label} ${title.toLowerCase()}s now start on ${chosen}.`,
                            );
                          }}
                          className={`w-1/2 ${field}`}
                        >
                          {!h.catalog.some((m) => m.id === current) && <option value={current}>{current}</option>}
                          {h.catalog.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  })}
                </div>
              ))}
          </Section>
          <Section title="Idle sessions" aside="lodge-wide">
            <p className={help}>
              Close a session nobody has used for this long, to free resources. Its conversation stays resumable. A
              session with a hold stays up.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {IDLE.map(([value, words]) => (
                <Pill
                  key={words}
                  size="lg"
                  on={!custom && idle === value}
                  disabled={busy}
                  onClick={() => {
                    setCustom(false);
                    if (idle !== value)
                      apply(
                        { idle_timeout_seconds: value },
                        value ? `Idle sessions will rest after ${words}.` : "Idle sessions will stay open.",
                      );
                  }}
                >
                  {words}
                </Pill>
              ))}
              {idle !== null && !IDLE.some(([value]) => value === idle) && (
                <Pill size="lg" on={!custom} disabled={busy} onClick={() => setCustom(false)}>
                  {idleWords(idle)}
                </Pill>
              )}
              <Pill size="lg" on={custom} disabled={busy} onClick={() => setCustom(true)}>
                Custom…
              </Pill>
            </div>
            {custom && (
              <form
                className="flex gap-2 mt-2"
                onSubmit={async (e) => {
                  e.preventDefault();
                  if (!customOk) return setNote("Enter a whole number, from 1 hour up to 365 days.");
                  if (
                    await apply(
                      { idle_timeout_seconds: seconds },
                      `Idle sessions will rest after ${idleWords(seconds)}.`,
                    )
                  )
                    setCustom(false);
                }}
              >
                <input
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  type="number"
                  min={1}
                  step={1}
                  inputMode="numeric"
                  aria-label="How long"
                  className={`w-24 ${field}`}
                />
                <select
                  value={unit}
                  onChange={(e) => setUnit(Number(e.target.value))}
                  aria-label="Hours or days"
                  className={field}
                >
                  <option value={HOUR}>hours</option>
                  <option value={24 * HOUR}>days</option>
                </select>
                <Button type="submit" size="sm" tone="main" disabled={busy || !amount}>
                  Set
                </Button>
              </form>
            )}
          </Section>
          <LodgeConnectors wolts={wolts} onAsk={onAsk} />
          <Section title="Flags" aside="read-only">
            {data.flags === null ? (
              <p className={help}>The lodge could not report its flags. Its log has the details.</p>
            ) : (
              <details>
                <summary className="text-note cursor-pointer">{data.flags.length} flags</summary>
                <p className={`mt-2 ${help}`}>
                  A flag changes in woltspace.json or in the lodge's environment. `woltspace flags` prints this same
                  report.
                </p>
                {data.flags.map((f) => (
                  <div key={f.flag} className="py-2 border-b border-line last:border-0">
                    <div className="flex items-baseline gap-2">
                      <span className="flex-1 min-w-0 text-note">{f.title || f.flag}</span>
                      <span className="font-mono text-label text-dim">{f.state}</span>
                    </div>
                    <div className="font-mono text-label text-dim break-all">
                      {f.flag}
                      {f.source ? ` · ${f.source}` : ""}
                    </div>
                    {f.note && <div className="text-label text-dim">{f.note}</div>}
                  </div>
                ))}
              </details>
            )}
          </Section>
        </>
      )}
    </div>
  );
}

export function LodgeSettings({ onClose, wolts, onAsk, onColours }: { onClose: () => void } & Asking & Colours) {
  return (
    <Sheet
      label="Lodge settings"
      onClose={onClose}
      z="var(--z-index-sheet)"
      size="tall"
      head={(bye) => (
        <div className="flex-none px-4 pt-2 pb-2 border-b border-line">
          <Grabber />
          <div className="flex items-center gap-2">
            <b className="flex-1 min-w-0 truncate font-mono text-ui text-dim tracking-wide">LODGE SETTINGS</b>
            <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={bye} />
          </div>
        </div>
      )}
    >
      {() => <LodgeSettingsBody wolts={wolts} onAsk={onAsk} onColours={onColours} />}
    </Sheet>
  );
}
