// Detail sheet for an unlinked ("shadow") live session: shows its status/engine and lets the owner attach a chat,
// open its terminal, or stop it (2-tap confirm). Built from src/ui/ Sheet, Face, Chip and Button.
import { MessageCircle, Square, SquareTerminal } from "lucide-react";
import { useState } from "react";
import { woltColor, woltFace, type Ctx } from "./Message";
import { stopLodgeSession, type LodgeSession } from "./room";
import { sessionAgo, type EnrichedSession } from "./sessionsListModel";
import { Button } from "./ui/Button";
import { Face } from "./ui/Face";
import { Chip, type DOT } from "./ui/parts";
import { Sheet } from "./ui/Sheet";

function dotState(s: EnrichedSession["state"]): keyof typeof DOT {
  if (s === "waiting") return "waiting";
  if (s === "working") return "working";
  if (s === "resting") return "resting";
  return "off";
}

export function SessionInspectSheet({
  item,
  ctx,
  terminalHere,
  onClose,
  onAttach,
  onOpenTerminal,
  onStopped,
}: {
  item: EnrichedSession;
  ctx: Ctx;
  terminalHere?: boolean;
  onClose: () => void;
  onAttach?: (wolt: string, sessionName: string) => void;
  onOpenTerminal?: (session: LodgeSession) => void;
  onStopped: (session: LodgeSession) => void;
}) {
  const [confirmStop, setConfirmStop] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [err, setErr] = useState("");
  const terminalHref =
    item.session.terminal || (terminalHere ? `/tui?session=${encodeURIComponent(item.session.name)}` : "");

  const stop = async () => {
    setStopping(true);
    setErr("");
    const fail = await stopLodgeSession(item.session.wolt, item.session.name);
    setStopping(false);
    if (fail) {
      setErr(fail);
      return;
    }
    onStopped(item.session);
    onClose();
  };

  return (
    <Sheet label={`${item.session.wolt} ${item.tag}`} size="fit" onClose={onClose}>
      {() => (
        <div className="flex flex-col gap-3 pb-2">
          <div className="flex items-center gap-3">
            <Face
              src={woltFace(item.session.wolt, ctx.wolts.find((w) => w.wolt === item.session.wolt)?.creature)}
              size="lg"
              state={dotState(item.state)}
              busy={item.state === "working"}
            />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <b className="font-mono text-lead font-bold" style={{ color: woltColor(item.session.wolt, ctx.wolts) }}>
                  {item.session.wolt}
                </b>
                <span className="font-mono text-ui text-dim">{item.tag}</span>
                <Chip>no chat</Chip>
              </div>
              <p className="m-0 mt-1 text-body text-ink">{item.headline}</p>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {item.engineLine && <Chip>{item.engineLine}</Chip>}
            <Chip>{item.state}</Chip>
            {item.lastAt > 0 && <Chip>{sessionAgo(item.lastAt)}</Chip>}
          </div>

          <p className="m-0 text-note text-dim">
            Running in the lodge without a phone chat attached yet. Attach a chat to talk to it, open its terminal, or
            stop it.
          </p>

          <div className="flex flex-wrap gap-2 pt-1">
            {onAttach && (
              <Button
                tone="main"
                size="md"
                icon={<MessageCircle size={15} />}
                onClick={() => {
                  onAttach(item.session.wolt, item.session.name);
                  onClose();
                }}
              >
                Attach chat & talk
              </Button>
            )}
            {(onOpenTerminal || terminalHref) && (
              <Button
                tone="plain"
                size="md"
                icon={<SquareTerminal size={15} />}
                onClick={() => {
                  if (onOpenTerminal) onOpenTerminal(item.session);
                  else if (terminalHref) window.open(terminalHref, "_blank", "noopener,noreferrer");
                }}
              >
                Terminal
              </Button>
            )}
            {confirmStop ? (
              <>
                <Button tone="warm" size="md" icon={<Square size={14} />} disabled={stopping} onClick={stop}>
                  {stopping ? "Stopping…" : "Confirm stop?"}
                </Button>
                <Button tone="quiet" size="md" onClick={() => setConfirmStop(false)}>
                  Cancel
                </Button>
              </>
            ) : (
              <Button tone="quiet" size="md" icon={<Square size={14} />} onClick={() => setConfirmStop(true)}>
                Stop
              </Button>
            )}
          </div>
          {err && <p className="m-0 text-small text-acc">{err}</p>}
        </div>
      )}
    </Sheet>
  );
}
