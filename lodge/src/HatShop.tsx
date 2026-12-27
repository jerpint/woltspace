// Hats, on the wolt card (Profile.tsx): tap a hat to wear it, "none" to take it off. Everyone in the room sees the
// hats on the faces.
import { useEffect, useRef, useState } from "react";
import { HATS, hatSrc, NO_HAT } from "./hats";
import { say } from "./room";

// once the room took it, ask the room again now: with pushes on the page polls only every 30 s, so a hat waited that long
const post = async (url: string, body: unknown) => {
  const err = await say(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!err) dispatchEvent(new Event("room:refresh"));
  return err;
};
export const putFace = (hat: string) => post("/api/face", { face: hat ? "hat-" + hat : "" });
export const putLook = (wolt: string, look: Record<string, string> | undefined, hat: string) =>
  post("/api/look", { wolt, look: { ...look, hat } });

// one hat to tap, or "none"
function HatTile({
  hat,
  on,
  disabled,
  onClick,
  className = "",
}: {
  hat: { id: string; name: string };
  on: boolean;
  disabled?: boolean;
  onClick: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      aria-label={hat.name}
      title={hat.name}
      aria-pressed={on}
      onClick={onClick}
      className={`aspect-square grid place-items-center rounded-lg border cursor-pointer disabled:opacity-60 ${on ? "border-acc bg-acc-selected" : "border-line bg-transparent"} ${className}`}
    >
      {hatSrc(hat.id) ? (
        <img src={hatSrc(hat.id)} alt="" className="pixel w-7 h-7 object-contain" />
      ) : (
        <span className="font-mono text-tag text-dim">none</span>
      )}
    </button>
  );
}

// the hats in one row you swipe, for a small window (NewWolt.tsx). It opens on the hat already worn.
export function HatRow({ hat, pick }: { hat: string; pick: (hat: string) => void }) {
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = row.current,
      on = el?.querySelector<HTMLElement>("[aria-pressed=true]");
    if (el && on) el.scrollLeft = on.offsetLeft - (el.clientWidth - on.offsetWidth) / 2;
  }, []);
  return (
    <div ref={row} className="relative flex gap-1.5 overflow-x-auto overscroll-x-contain">
      {[{ id: NO_HAT, name: "none" }, ...HATS].map((h) => (
        <HatTile key={h.id} hat={h} on={hat === h.id} onClick={() => pick(h.id)} className="w-11 flex-none" />
      ))}
    </div>
  );
}

// `off` is what "none" saves: "" for a person, NO_HAT for a wolt (an empty look would bring its own hat back)
export function HatGrid({
  hat,
  put,
  off = "",
}: {
  hat: string;
  put: (hat: string) => Promise<string | null>;
  off?: string;
}) {
  const [busy, setBusy] = useState(false),
    [note, setNote] = useState(""),
    [picked, setPicked] = useState<string | null>(null);
  const on = picked ?? hat; // the hat you just tapped shows as chosen at once; the room's answer follows
  return (
    <div className="px-4 pb-3">
      <div className="grid grid-cols-6 gap-1.5">
        {[{ id: off, name: "none" }, ...HATS].map((h) => (
          <HatTile
            key={h.id || "none"}
            hat={h}
            on={on === h.id}
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              setPicked(h.id);
              const err = await put(h.id);
              setNote(err || "");
              if (err) setPicked(null);
              setBusy(false);
            }}
          />
        ))}
      </div>
      {note && <div className="pt-1 text-xs text-acc">{note}</div>}
    </div>
  );
}
