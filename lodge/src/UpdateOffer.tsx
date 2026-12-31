// A newer Woltspace release, at the top of the chat list and in the ☰ menu. The lodge asks once a day
// (`woltspace update --check`) and says so in its state; nothing is drawn until it does. A release on the installed
// line installs from here, on the second tap. One on a newer line has migration notes: it is shown with its notes and
// no button. The one on the chat list can be put away (✕): that is remembered on this device for that release only,
// and the menu keeps offering it.
import { useRef, useState } from "react";
import { ArrowUpCircle, X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { GentleButton } from "./GentleButton";
import { send } from "./room";
import type { Update } from "./update";
import { askWolt } from "./askWolt";

export type { Update };

// The lodge counts the installs it started, from each time its own program starts (`since`). A page that started one
// is told its number, and waits for a state that knows about it before it believes what the state says: an older
// state is still about the try before. A state from a program that started again knows nothing of it, and is believed.
export async function startUpdate(version: string): Promise<{ error: string; attempt?: number; since?: number }> {
  const r = await send("/api/update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version }),
  });
  const said = r ? await r.json().catch(() => null) : null;
  const num = (v: unknown) => (typeof v === "number" ? v : undefined);
  if (r?.ok) return { error: "", attempt: num(said?.attempt), since: num(said?.since) };
  return { error: (said && typeof said.error === "string" && said.error) || "The lodge did not answer." };
}

// What Ask a wolt writes for you. The wolt's own update skill covers the notes, the backup, your yes and the check.
export function updateRequest(update: Update): string {
  return (
    `Update this lodge from Woltspace ${update.installed} to ${update.target}. Use your woltspace-update skill: ` +
    `tell me what changes, ask me before the lodge restarts, and check that it is healthy after. ` +
    `Release notes: ${update.notes}`
  );
}

const PUT_AWAY_KEY = "lodge-update-put-away"; // the release this device said "not now" to

function putAway(): string {
  try {
    return localStorage.getItem(PUT_AWAY_KEY) || "";
  } catch {
    return "";
  }
}

export function UpdateOffer({ update, dismissible }: { update?: Update; dismissible?: boolean }) {
  const [open, setOpen] = useState(false);
  const [away, setAway] = useState(putAway);
  const [sending, setSending] = useState(""); // the release whose install is being asked for right now
  // the install this page started: the lodge's count of it, and which run of the lodge's program counted it
  const [pending, setPending] = useState<{ attempt: number; since?: number } | null>(null);
  const [error, setError] = useState("");
  // another release than the one this card was about: it starts closed, and needs its own first tap
  const [shown, setShown] = useState(update?.target);
  if (update && shown !== update.target) {
    setShown(update.target);
    setOpen(false);
    setPending(null);
    setError("");
  }
  const offered = useRef(update?.target); // what is on offer when a late answer comes back
  offered.current = update?.target;
  if (!update) return null;
  const known = update.attempt ?? 0;
  // once the state knows about this page's install, the state is the truth: it runs, or it failed and says why
  const waiting = !!pending && pending.since === update.since && pending.attempt > known;
  const running = sending === update.target || !!update.running || waiting;
  const failed = error || (waiting ? "" : update.error) || "";
  // an install that is running is always shown: the page is about to go away for a minute
  if (dismissible && !running && away === update.target) return null;
  const dismiss = () => {
    setAway(update.target);
    try {
      localStorage.setItem(PUT_AWAY_KEY, update.target);
    } catch {
      // not remembered: it still holds until the page is closed
    }
  };
  const ask = () => askWolt(updateRequest(update));
  const go = async () => {
    const target = update.target;
    setError("");
    setSending(target);
    const said = await startUpdate(target);
    setSending((now) => (now === target ? "" : now));
    if (offered.current !== target) return; // the answer is about a release this card no longer shows
    if (said.error) setError(said.error);
    else setPending({ attempt: said.attempt ?? known + 1, since: said.since ?? update.since });
  };
  return (
    <section aria-label="Woltspace update" className="flex-none m-3 rounded-card border border-line bg-panel">
      <div className="flex items-center">
        <GentleButton
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="flex-1 min-w-0 flex items-center gap-2 px-3 py-2 border-0 bg-transparent text-ink cursor-pointer text-left rounded-card hover:bg-wash"
        >
          <ArrowUpCircle size={16} className="flex-none text-acc" aria-hidden />
          <span className="flex-1 min-w-0 truncate text-small font-semibold">
            {running ? "Updating…" : update.direct ? `Update to ${update.target}` : `Woltspace ${update.target} is out`}
          </span>
        </GentleButton>
        {dismissible && !running && (
          <IconButton
            size="sm"
            press="none"
            tone="plain"
            label="Not now"
            icon={<X size={16} aria-hidden />}
            onClick={dismiss}
            className="flex-none mr-1"
          />
        )}
      </div>
      {open && (
        <div className="px-3 pb-3 text-small text-dim">
          <p className="m-0 mb-2">
            Woltspace {update.installed} → {update.target}.{" "}
            <a href={update.notes} target="_blank" rel="noreferrer" className="text-acc underline">
              Release notes
            </a>
          </p>
          {running ? (
            <p className="m-0">The lodge is restarting. This page comes back by itself in about a minute.</p>
          ) : update.direct ? (
            <>
              <p className="m-0 mb-2.5">
                A wolt you pick updates the lodge with you and checks it after. The lodge restarts for about a minute.
                Sessions keep running.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button tone="main" size="sm" onClick={ask}>
                  Ask a wolt
                </Button>
                <Button size="sm" onClick={() => void go()}>
                  Update now
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="m-0 mb-2.5">
                This is a new release line with migration steps. A wolt can do them with you.
              </p>
              <Button tone="main" size="sm" onClick={ask}>
                Ask a wolt
              </Button>
            </>
          )}
          {failed && !running && <p className="m-0 mt-2 text-acc">Last try failed: {failed}</p>}
        </div>
      )}
    </section>
  );
}
