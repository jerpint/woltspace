// The same creature-specific working indicator can fit under a message or in a chat row.
import { useEffect, useState } from "react";
import { woltFace } from "./Message";
import { LORE } from "./sprites";

export function WorkingLore({
  wolt,
  name,
  creature,
  away = false,
  showName = true,
}: {
  wolt: string;
  name?: string; // what to say, if its rename differs from its folder (wolt)
  creature?: string;
  away?: boolean;
  showName?: boolean;
}) {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (away) return;
    const timer = window.setInterval(() => setTick((n) => n + 1), 2400);
    return () => window.clearInterval(timer);
  }, [away]);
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
    </>
  );
}
