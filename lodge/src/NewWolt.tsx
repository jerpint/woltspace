// A new wolt, made from the map: a name and a creature, as the lodge's own new-wolt page asks. The lodge checks both,
// makes the wolt and starts its first session; it then walks onto the map with the next update.
import { useEffect, useState } from "react";
import { Sheet } from "./ui/Sheet";

type Kind = { id: string; emoji: string };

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
      <button
        type="button"
        onClick={show}
        className="mt-3 p-0 border-0 bg-transparent text-small text-dim underline cursor-pointer"
      >
        Archived wolts
      </button>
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
  const [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    fetch("/api/creatures")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { creatures: Kind[] }) => {
        setKinds(d.creatures);
        setKind((k) => k || d.creatures[0]?.id || "");
      })
      .catch(() => {
        setKinds([]);
        setError("The lodge isn't answering. Try again in a moment.");
      });
  }, []);
  const ready = !!name.trim() && !!kind && !busy;
  async function make(bye: () => void) {
    if (!ready) return;
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/wolts/new", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), creature: kind }),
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
  return (
    <Sheet label="New wolt" onClose={onClose} size="fit" still>
      {(bye) => (
        <form
          className="px-5 pb-5 pt-1"
          onSubmit={(e) => {
            e.preventDefault();
            make(bye);
          }}
        >
          <b className="block font-mono text-ui text-dim tracking-wide mb-3">NEW WOLT</b>
          <label className="block text-small text-dim mb-1" htmlFor="new-wolt-name">
            Name
          </label>
          <input
            id="new-wolt-name"
            autoFocus
            value={name}
            maxLength={20}
            onChange={(e) => setName(e.target.value)}
            placeholder="maple"
            className="w-full h-11 px-3 rounded-field border border-line bg-white text-chat text-ink outline-none focus:border-acc"
          />
          <span className="block text-small text-dim mt-2 mb-1">Creature</span>
          <div className="flex flex-wrap gap-2">
            {kinds === null ? (
              <span className="text-small text-dim">…</span>
            ) : (
              kinds.map((k) => (
                <button
                  key={k.id}
                  type="button"
                  aria-pressed={kind === k.id}
                  onClick={() => setKind(k.id)}
                  className={`h-10 px-3 inline-flex items-center gap-1.5 rounded-full border font-mono text-ui cursor-pointer ${kind === k.id ? "border-acc bg-acc text-white" : "border-line bg-white text-ink"}`}
                >
                  <span aria-hidden="true">{k.emoji}</span>
                  {k.id}
                </button>
              ))
            )}
          </div>
          {error && (
            <p role="alert" className="mt-3 mb-0 text-small text-[color:var(--color-danger,#b4442c)]">
              {error}
            </p>
          )}
          <button
            type="submit"
            disabled={!ready}
            className="mt-4 w-full h-11 rounded-xl border-0 bg-acc text-white font-semibold text-chat cursor-pointer disabled:opacity-50 disabled:cursor-default"
          >
            {busy ? "Making it…" : "Make the wolt"}
          </button>
          <p className="mt-2 mb-0 text-small text-dim">It wakes up with its first session; its chat opens here.</p>
          <Archived />
        </form>
      )}
    </Sheet>
  );
}
