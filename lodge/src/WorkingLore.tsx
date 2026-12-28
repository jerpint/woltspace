// The same creature-specific working indicator can fit under a message or in a chat row.
import { woltFace } from "./Message";
import { LORE } from "./sprites";
import { useTick } from "./useTick";

export function WorkingLore({
  wolt,
  name,
  creature,
  away = false,
  showName = true,
  peek = false,
}: {
  wolt: string;
  name?: string; // what to say, if its rename differs from its folder (wolt)
  creature?: string;
  away?: boolean;
  showName?: boolean;
  peek?: boolean; // the row is a button: say so at its far end
}) {
  const tick = useTick(!away);
  const said = name || wolt;
  const lines = LORE[creature || ""] || LORE.beaver;
  return (
    <>
      <img src={woltFace(wolt, creature)} alt="" className="gnaw-img pixel flex-none w-6 h-6" />
      {away ? (
        <span className="overflow-hidden text-ellipsis text-dim">can't reach {said} · messages wait</span>
      ) : (
        <span key={tick} className="lore new min-w-0 flex-1 overflow-hidden text-ellipsis">
          {showName ? `${said}: ` : ""}
          {lines[(tick + wolt.length) % lines.length]}
        </span>
      )}
      {peek && !away && (
        // keyed like the words, so the two gradients start over together and stay in step
        <span key={`peek-${tick}`} aria-hidden="true" className="lore flex-none pl-1">
          peek ›
        </span>
      )}
    </>
  );
}
