// A brand new lodge: no chat yet, and the starter wolt (the one the lodge installed on its first start, Onboardie in the
// starter lodge) waits to show you around. Home and the empty chat list both lead with this card, so the first thing a
// newcomer sees says who to talk to. It goes away on its own once there is a chat.
import { useState } from "react";
import { Button } from "./ui/Button";
import { woltFace } from "./Message";
import { woltName } from "./room";
import { woltHat } from "./hats";
import { woltSprite } from "./sprites";
import { Press } from "./ui/Press";
import "./Welcome.css";
import type { State, Wolt } from "./room";

// the wolt to greet: the lodge's starter, while it is in the lodge and switched on. The lodge stops marking it once
// you have said hi to it (phone_connector say_hello), so the card goes for good. `origin` is read here only, so it
// stays out of room.ts's Wolt.
export const starterWolt = (state: State): Wolt | undefined =>
  state.lodge
    ? state.members.wolts.find((w) => (w as Wolt & { origin?: string }).origin === "starter" && !w.paused)
    : undefined;

export function Welcome({
  wolt,
  state,
  onHello,
  compact,
}: {
  wolt: Wolt;
  state: State;
  onHello: (wolt: string) => Promise<unknown>;
  compact?: boolean; // one line, for a chat list that sits beside Home's own card (the desk)
}) {
  const [busy, setBusy] = useState(false); // waking it: one tap is one session
  const named = woltName(wolt.wolt, state.members.wolts),
    name = named === wolt.wolt ? named.charAt(0).toUpperCase() + named.slice(1) : named; // a folder name still reads as a name
  const hi = () => {
    if (busy) return;
    setBusy(true);
    onHello(wolt.wolt).finally(() => setBusy(false));
  };
  if (compact)
    return (
      <div className="rounded-card border border-line bg-panel shadow-card p-3 flex items-center gap-3">
        <img src={woltFace(wolt.wolt, wolt.creature)} alt="" className="pixel w-9 h-9 flex-none" />
        <span className="min-w-0 flex-1 text-ui text-ink-soft">New here? Start with {name}.</span>
        <Button tone="main" size="sm" disabled={busy} onClick={hi}>
          {busy ? "Waking…" : "Say hi"}
        </Button>
      </div>
    );
  // the full card is classic Home's starter scene, as it was: a speech bubble, the wolt, a "press start" button
  return (
    <div className="ws-start">
      <div className="ws-start-bubble">
        Hey! I'm {name}.
        <br />
        Want to build something?
      </div>
      <img src={woltSprite(wolt.creature, woltHat(wolt.wolt, state.looks))} alt="" className="ws-start-sprite pixel" />
      <Press className="ws-start-button" disabled={busy} onClick={hi}>
        {busy ? `Waking ${name}…` : `Say hi to ${name}`}
      </Press>
      <span className="ws-start-sub">your first wolt</span>
    </div>
  );
}
