// A newer Woltspace release, at the foot of the chat list. The lodge asks once a day (`woltspace update --check`) and
// says so in its state; nothing is drawn until it does. A release on the installed line installs from here, on the
// second tap. One on a newer line has migration notes: it is shown with its notes and no button.
import { useState } from "react";
import { ArrowUpCircle } from "lucide-react";
import { Button } from "./ui/Button";
import { GentleButton } from "./GentleButton";
import { send, type State } from "./room";

export type Update = NonNullable<State["update"]>;

export async function startUpdate(version: string): Promise<string> {
  const r = await send("/api/update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ version }),
  });
  if (r?.ok) return "";
  const said = r ? await r.json().catch(() => null) : null;
  return (said && typeof said.error === "string" && said.error) || "The lodge did not answer.";
}

export function UpdateOffer({ update }: { update?: Update }) {
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false);
  const [error, setError] = useState("");
  if (!update) return null;
  const running = started || !!update.running;
  const failed = error || update.error || "";
  const go = async () => {
    setError("");
    setStarted(true);
    const problem = await startUpdate(update.target);
    if (problem) {
      setStarted(false);
      setError(problem);
    }
  };
  return (
    <section aria-label="Woltspace update" className="flex-none m-3 rounded-card border border-line bg-panel">
      <GentleButton
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
        className="w-full flex items-center gap-2 px-3 py-2 border-0 bg-transparent text-ink cursor-pointer text-left rounded-card hover:bg-wash"
      >
        <ArrowUpCircle size={16} className="flex-none text-acc" aria-hidden />
        <span className="flex-1 min-w-0 truncate text-small font-semibold">
          {running ? "Updating…" : update.direct ? `Update to ${update.target}` : `Woltspace ${update.target} is out`}
        </span>
      </GentleButton>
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
              <p className="m-0 mb-2.5">The lodge restarts for about a minute. Sessions keep running.</p>
              <Button tone="main" size="sm" onClick={() => void go()}>
                Update now
              </Button>
            </>
          ) : (
            <p className="m-0">This is a new release line with migration steps. Ask a wolt to update the lodge.</p>
          )}
          {failed && !running && <p className="m-0 mt-2 text-acc">Last try failed: {failed}</p>}
        </div>
      )}
    </section>
  );
}
