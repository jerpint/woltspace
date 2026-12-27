// What a new wolt runs on (NewWolt.tsx): one line that says it, "Claude Code · Opus". A tap opens two rows to swipe, the
// engines and the picked engine's models. Left alone, the wolt follows the lodge's own choice, now and later.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown } from "lucide-react";
import { fetchHarnesses, type Harness } from "./tend";
import { Press } from "./ui/Press";
import { Pill } from "./ui/Pill";

// the lodge's own line icon for each engine, built into the app and tinted with the text around it
const ICONS = import.meta.glob<string>("../../public/static/engines/*.svg", {
  eager: true,
  query: "?url",
  import: "default",
});
function EngineIcon({ h }: { h: Harness }) {
  const url = ICONS[`../../public${h.icon}`];
  if (!url) return h.emoji ? <span aria-hidden="true">{h.emoji}</span> : null;
  const mask = `url("${url}") center / contain no-repeat`;
  return <span aria-hidden="true" className="w-4 h-4 flex-none bg-current" style={{ mask, WebkitMask: mask }} />;
}

// `harness` and `model` are "" while they are the lodge's own choice
export type Engine = { harness: string; model: string };
export const LODGE_ENGINE: Engine = { harness: "", model: "" };

// a row you swipe, which opens on the one that is picked
function Row({ label, on, children }: { label: string; on: string; children: ReactNode }) {
  const row = useRef<HTMLDivElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `on` changing is what asks for it
  useEffect(() => {
    const el = row.current,
      it = el?.querySelector<HTMLElement>("[aria-pressed=true]");
    if (el && it) el.scrollTo({ left: it.offsetLeft - (el.clientWidth - it.offsetWidth) / 2 });
  }, [on]);
  return (
    <>
      <span className="block text-small text-dim mt-2 mb-1">{label}</span>
      <div ref={row} className="relative flex gap-1.5 overflow-x-auto overscroll-x-contain">
        {children}
      </div>
    </>
  );
}

export function EnginePick({
  size,
  engine,
  pick,
}: {
  size: string; // the creature's size: each engine has a usual model for it
  engine: Engine;
  pick: (engine: Engine) => void;
}) {
  const [all, setAll] = useState<{ default: string; harnesses: Harness[] } | null>(null),
    [open, setOpen] = useState(false);
  useEffect(() => {
    let here = true;
    fetchHarnesses().then((d) => here && setAll(d));
    return () => {
      here = false;
    };
  }, []);
  const chosen = all?.harnesses.find((h) => h.id === (engine.harness || all.default));
  if (!all || !chosen) return null; // the lodge didn't say: the wolt gets the lodge's own choice
  const usual = chosen.models[size as keyof Harness["models"]] || "",
    model = engine.model || usual,
    named = chosen.catalog.find((m) => m.id === model)?.label || model;
  return (
    <>
      <Press
        press="none"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="mt-3 w-full h-9 flex items-center gap-1.5 p-0 border-0 bg-transparent text-small text-dim text-left cursor-pointer"
      >
        <span className="flex-none">Runs on</span>
        <span className="flex-1 min-w-0 flex items-center gap-1.5 text-ink font-semibold">
          <EngineIcon h={chosen} />
          <span className="truncate">{named ? `${chosen.label} · ${named}` : chosen.label}</span>
        </span>
        <ChevronDown size={16} className={`flex-none transition-transform ${open ? "rotate-180" : ""}`} />
      </Press>
      {open && (
        <>
          <Row label="Engine" on={chosen.id}>
            {all.harnesses.map((h) => (
              <Pill
                key={h.id}
                size="lg"
                on={h.id === chosen.id}
                onClick={() => h.id !== chosen.id && pick({ harness: h.id === all.default ? "" : h.id, model: "" })}
                icon={<EngineIcon h={h} />}
              >
                {h.label}
                {h.experimental ? " · beta" : ""}
              </Pill>
            ))}
          </Row>
          {chosen.catalog.length > 0 && (
            <Row label="Model" on={`${chosen.id} ${model}`}>
              {chosen.catalog.map((m) => (
                <Pill
                  key={m.id}
                  size="lg"
                  on={m.id === model}
                  onClick={() => pick({ harness: engine.harness, model: m.id === usual ? "" : m.id })}
                >
                  {m.label}
                </Pill>
              ))}
            </Row>
          )}
          {chosen.freeform_model && (
            <input
              value={chosen.catalog.some((m) => m.id === engine.model) ? "" : engine.model}
              maxLength={160}
              onChange={(e) => pick({ harness: engine.harness, model: e.target.value.trim() })}
              placeholder="or type another: provider/model"
              aria-label="Another model"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              className="mt-2 w-full h-11 px-3 rounded-field border border-line bg-surface text-chat text-ink outline-none focus:border-acc"
            />
          )}
        </>
      )}
    </>
  );
}
