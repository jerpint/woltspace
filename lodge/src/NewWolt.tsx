// A new wolt: a name, an engine, a creature and its model, as the lodge's own new-wolt page asks. The lodge checks them,
// makes the wolt and starts its first session; it then walks onto the map with the next update.
import { useEffect, useState } from "react";
import { woltColor } from "./Message";
import { SPRITES, woltAvatar } from "./sprites";
import { fetchHarnesses, type Harness } from "./tend";
import { Button, LinkButton } from "./ui/Button";
import { Pill } from "./ui/Pill";
import { Press } from "./ui/Press";
import { Sheet } from "./ui/Sheet";

type Size = "otter" | "beaver" | "raccoon";
type Kind = { id: string; emoji: string; size?: string };
// what each size is like, as the lodge's classic new-wolt page says it
const PACE: Record<Size, string> = { otter: "Quick", beaver: "Builder", raccoon: "Thinker" };
// An engine's mark: the lodge's own line icon (the one its classic pages draw), built into this app so it shows on any
// host the app is served from, and tinted with the text around it so it turns white on a picked pill. The emoji only
// for an engine the app has no icon for.
const ICONS = import.meta.glob<string>("../../public/static/engines/*.svg", {
  eager: true,
  query: "?url",
  import: "default",
});
const iconFor = (path: string) => (path.startsWith("/static/engines/") ? ICONS[`../../public${path}`] : undefined);
export function EngineIcon({ h }: { h: Pick<Harness, "icon" | "emoji"> }) {
  const url = iconFor(h.icon || "");
  if (url)
    return (
      <span
        aria-hidden="true"
        className="inline-block w-4 h-4 shrink-0 bg-current"
        style={{
          mask: `url("${url}") center / contain no-repeat`,
          WebkitMask: `url("${url}") center / contain no-repeat`,
        }}
      />
    );
  return h.emoji ? <span aria-hidden="true">{h.emoji}</span> : null;
}
const sizeOf = (k: Kind): Size | undefined => {
  const s = k.size || k.id;
  return s in PACE ? (s as Size) : undefined;
};

// under the new-wolt form: the wolts that were archived, asked for only when opened. One tap brings one back, folder
// and all; it walks onto the map with the next update.
function Archived() {
  const [list, setList] = useState<{ wolt: string; creature: string }[] | null>(null),
    [open, setOpen] = useState(false),
    [busy, setBusy] = useState(""),
    [note, setNote] = useState("");
  const show = async () => {
    setOpen(true);
    setNote("");
    try {
      const r = await fetch("/api/wolts/archived");
      if (!r.ok) throw new Error();
      setList((await r.json()).wolts || []);
    } catch {
      setNote("The lodge isn't answering.");
    }
  };
  const back = async (wolt: string) => {
    setBusy(wolt);
    setNote("");
    try {
      const r = await fetch("/api/wolts/unarchive", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ wolt }),
      });
      if (r.ok) {
        setList((l) => (l || []).filter((x) => x.wolt !== wolt));
        window.dispatchEvent(new Event("room:refresh"));
      } else setNote((await r.json().catch(() => ({}))).error || "The lodge couldn't bring it back.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
    setBusy("");
  };
  if (!open)
    return (
      <LinkButton tone="quiet" underline onClick={show} className="mt-3">
        Archived wolts
      </LinkButton>
    );
  return (
    <div className="mt-4 pt-3 border-t border-line">
      <b className="block font-mono text-label text-dim tracking-wide mb-1">ARCHIVED</b>
      {!list ? (
        !note && <span className="text-small text-dim">…</span>
      ) : !list.length ? (
        <p className="m-0 text-small text-dim">No archived wolt.</p>
      ) : (
        list.map((x) => (
          <div key={x.wolt} className="flex items-center gap-2 py-1.5">
            <b className="flex-1 min-w-0 truncate font-mono text-ui">{x.wolt}</b>
            <button
              type="button"
              disabled={!!busy}
              onClick={() => back(x.wolt)}
              className="h-9 px-3 rounded-lg border border-line bg-white text-small font-semibold text-ink cursor-pointer disabled:opacity-50"
            >
              {busy === x.wolt ? "Bringing back…" : "Bring back"}
            </button>
          </div>
        ))
      )}
      {note && <p className="mt-1 mb-0 text-small text-acc">{note}</p>}
    </div>
  );
}

export function NewWoltSheet({ onClose, onMade }: { onClose: () => void; onMade?: (wolt: string) => void }) {
  const [kinds, setKinds] = useState<Kind[] | null>(null),
    [kind, setKind] = useState(""),
    [name, setName] = useState("");
  const [engines, setEngines] = useState<{ default: string; harnesses: Harness[] } | null>(null),
    [engine, setEngine] = useState(""),
    [model, setModel] = useState(""); // "" follows the usual model for the creature's size
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/creatures")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { creatures: Kind[] }) => {
        setKinds(d.creatures);
        setKind((k) => k || d.creatures.find((c) => c.id === "beaver")?.id || d.creatures[0]?.id || "");
      })
      .catch(() => {
        setKinds([]);
        setError("The lodge isn't answering. Try again in a moment.");
      });
    fetchHarnesses().then((d) => {
      setEngines(d || { default: "", harnesses: [] });
      setEngine((e) => e || d?.default || d?.harnesses[0]?.id || "");
    });
  }, []);
  const chosen = engines?.harnesses.find((h) => h.id === engine);
  const picked = kinds?.find((k) => k.id === kind);
  const usualFor = (k?: Kind) => {
    const s = k && sizeOf(k);
    return (s && chosen?.models[s]) || "";
  };
  const labelOf = (id: string) => chosen?.catalog.find((m) => m.id === id)?.label || id;
  const usual = usualFor(picked);
  const listed = !!chosen && !chosen.freeform_model && chosen.catalog.length > 0;
  const pin = model && model !== usual ? model : "";
  const ready = !!name.trim() && !!kind && !busy;
  function pickEngine(id: string) {
    setEngine(id);
    // a model chosen by hand stays only if the new engine offers it too
    const next = engines?.harnesses.find((h) => h.id === id);
    setModel((m) => (m && next?.catalog.some((x) => x.id === m) ? m : ""));
  }
  async function make(bye: () => void) {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/wolts/new", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          creature: kind,
          ...(engine ? { harness: engine } : {}),
          ...(pin ? { model: pin } : {}),
        }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        setError(d.error || "The lodge couldn't make it.");
        setBusy(false);
        return;
      }
      onMade?.(d.wolt || name.trim());
      bye();
    } catch {
      setError("Couldn't reach the lodge. Try again.");
      setBusy(false);
    }
  }
  const label = "block font-mono text-label text-dim tracking-wide mt-4 mb-1.5";
  return (
    <Sheet label="New wolt" onClose={onClose} size="fit" still>
      {(bye) => (
        <form
          className="px-5 pb-5 pt-1 max-w-xl w-full mx-auto"
          onSubmit={(e) => {
            e.preventDefault();
            make(bye);
          }}
        >
          <b className="block font-mono text-ui text-dim tracking-wide mb-3">NEW WOLT</b>
          <label className="block font-mono text-label text-dim tracking-wide mb-1.5" htmlFor="new-wolt-name">
            NAME
          </label>
          <input
            id="new-wolt-name"
            autoFocus
            value={name}
            maxLength={40}
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => setName(e.target.value)}
            placeholder="Wolter White"
            className="w-full h-11 px-3 rounded-field border border-line bg-white text-chat text-ink outline-none focus:border-acc"
          />
          <span className={label}>
            ENGINE <span className="normal-case tracking-normal">· change it later in Settings</span>
          </span>
          <div className="flex flex-wrap gap-2">
            {engines === null ? (
              <span className="text-small text-dim">…</span>
            ) : !engines.harnesses.length ? (
              <span className="text-small text-dim">The lodge default.</span>
            ) : (
              engines.harnesses.map((h) => (
                <Pill
                  key={h.id}
                  size="lg"
                  on={engine === h.id}
                  onClick={() => pickEngine(h.id)}
                  icon={<EngineIcon h={h} />}
                >
                  {h.label}
                  {h.experimental ? " · beta" : ""}
                </Pill>
              ))
            )}
          </div>
          <span className={label}>WORKING STYLE</span>
          <div className="grid grid-cols-3 gap-2">
            {kinds === null ? (
              <span className="text-small text-dim">…</span>
            ) : (
              kinds.map((k) => {
                const on = kind === k.id,
                  s = sizeOf(k),
                  m = usualFor(k);
                return (
                  <Press
                    key={k.id}
                    aria-pressed={on}
                    onClick={() => setKind(k.id)}
                    className={`min-w-0 rounded-card border-[1.5px] px-2 pt-3 pb-2.5 text-center cursor-pointer transition ${on ? "border-acc bg-acc-soft" : "border-line bg-white hover:border-acc"}`}
                  >
                    {SPRITES[k.id] ? (
                      <img
                        src={woltAvatar(k.id, woltColor(name.trim() || k.id))}
                        alt=""
                        className="pixel block w-12 h-12 mx-auto"
                      />
                    ) : (
                      <span aria-hidden="true" className="grid place-items-center w-12 h-12 mx-auto text-3xl">
                        {k.emoji}
                      </span>
                    )}
                    <b className="block mt-1.5 font-mono text-ui text-ink capitalize truncate">{k.id}</b>
                    <span className="block text-small text-dim">
                      {s ? (k.id === s ? PACE[s] : `like ${s}`) : "\u00a0"}
                    </span>
                    {m && (
                      <span className="block mt-1 font-mono text-label text-dim truncate">
                        {on && pin ? labelOf(pin) : labelOf(m)}
                      </span>
                    )}
                  </Press>
                );
              })
            )}
          </div>
          {listed && chosen && (
            <>
              <span className={label}>MODEL</span>
              <div className="flex flex-wrap gap-1.5">
                {chosen.catalog.map((m) => (
                  <Pill key={m.id} on={(pin || usual) === m.id} onClick={() => setModel(m.id)}>
                    {m.label}
                    {m.id === usual ? " · default" : ""}
                  </Pill>
                ))}
              </div>
            </>
          )}
          {chosen?.freeform_model && (
            <>
              <label className={label} htmlFor="new-wolt-model">
                MODEL
              </label>
              <input
                id="new-wolt-model"
                value={model}
                maxLength={160}
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => setModel(e.target.value)}
                placeholder={usual || "provider/model"}
                className="w-full h-11 px-3 rounded-field border border-line bg-white text-chat text-ink outline-none focus:border-acc"
              />
            </>
          )}
          {error && (
            <p role="alert" className="mt-3 mb-0 text-small text-[color:var(--color-danger,#b4442c)]">
              {error}
            </p>
          )}
          <Button type="submit" tone="main" size="lg" press="none" disabled={!ready} className="mt-5 w-full">
            {busy ? "Making it…" : "Make the wolt"}
          </Button>
          <p className="mt-2 mb-0 text-small text-dim">It wakes up with its first session; its chat opens here.</p>
          <Archived />
        </form>
      )}
    </Sheet>
  );
}
