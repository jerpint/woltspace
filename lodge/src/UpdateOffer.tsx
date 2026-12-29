// A newer Woltspace release: a warning across the top of the app that opens a "Software update" sheet. The lodge asks
// as it boots, then daily (`woltspace update --check`) and says so in its state; nothing is drawn until it does. A
// release on the installed line installs from the sheet, with its progress (updateJob.ts), and the page reloads when
// the new release answers. One on a newer line has migration notes: it is shown with its notes and no button.
import { useEffect, useState } from "react";
import { ArrowUpCircle, TriangleAlert, X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { Grabber, Sheet } from "./ui/Sheet";
import { GentleButton } from "./GentleButton";
import { useUpdateJob } from "./updateJob";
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

const reloadPage = () => location.reload();

export function UpdateOffer({
  update,
  release,
  reload = reloadPage,
}: {
  update?: Update;
  release?: string;
  reload?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  const { job, done, percent, slow, begin, end } = useUpdateJob(release, reload);
  // an install started elsewhere (another tab or phone) shows its progress here too; a failed one stops the bar
  useEffect(() => {
    if (update?.running && !job) begin(update.target);
    if (update?.error && !update.running && job) end();
  });
  const target = job?.target || update?.target;
  if (!target) return null;
  const failed = error || update?.error || "";
  const go = async () => {
    setError("");
    begin(target);
    const problem = await startUpdate(target);
    if (problem) {
      end();
      setError(problem);
    }
  };
  const title = !job ? "Update available" : done ? "Updated" : "Updating…";
  const progress = job && (
    <div
      role="progressbar"
      aria-label="Update progress"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className="h-1.5 rounded-full bg-line overflow-hidden"
    >
      <div className="h-full rounded-full bg-acc transition-[width] duration-500" style={{ width: `${percent}%` }} />
    </div>
  );
  return (
    <section aria-label="Woltspace update" className="flex-none bg-paper pt-safe">
      <div className="mx-2 my-2 rounded-card border border-line bg-panel shadow-card">
        <GentleButton
          type="button"
          aria-haspopup="dialog"
          onClick={() => setOpen(true)}
          className="w-full min-h-11 flex items-center gap-2.5 px-2 py-1.5 border-0 bg-transparent text-ink cursor-pointer text-left rounded-card hover:bg-wash"
        >
          <span className="flex-none grid place-items-center w-8 h-8 rounded-full bg-acc-soft text-acc">
            <TriangleAlert size={16} aria-hidden />
          </span>
          <span data-title className="flex-1 min-w-0 truncate font-mono text-small font-semibold">
            {title}
          </span>
          {job ? (
            <span className="flex-none pr-1 font-mono text-note font-semibold text-acc">{percent}%</span>
          ) : (
            <span className="flex-none flex items-center h-8 px-3 rounded-full bg-acc text-white font-mono text-note font-semibold">
              View
            </span>
          )}
        </GentleButton>
        {job && <div className="px-3 pb-2">{progress}</div>}
      </div>
      {open && (
        <Sheet
          label="Software update"
          onClose={() => setOpen(false)}
          z="var(--z-index-sheet)"
          size="fit"
          still
          head={(bye) => (
            <div className="flex-none px-4 pt-2 pb-2">
              <Grabber />
              <div className="flex items-center">
                <b className="flex-1 font-mono text-ui text-dim tracking-wide">Software update</b>
                <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={bye} />
              </div>
            </div>
          )}
        >
          {(bye) => (
            <>
              <div className="flex items-center gap-3 rounded-card border border-line bg-panel shadow-card p-3">
                <span className="flex-none grid place-items-center w-11 h-11 rounded-full bg-acc-soft text-acc">
                  <ArrowUpCircle size={22} aria-hidden />
                </span>
                <div className="min-w-0">
                  <div className="font-mono font-semibold text-ink">Woltspace {target}</div>
                  <div className="text-small text-dim">
                    {done ? "Installed" : `You have ${update?.installed || release}`}
                  </div>
                </div>
              </div>
              {job ? (
                <div className="my-3">
                  <div className="flex justify-between mb-1.5 font-mono text-small text-dim">
                    <span>{title}</span>
                    <span>{percent}%</span>
                  </div>
                  {progress}
                  <p className="mb-0 text-small text-dim">
                    {done
                      ? "Reloading your lodge…"
                      : slow
                        ? "This is taking longer than usual. Reload the page, or ask a wolt to look."
                        : "The lodge restarts along the way. Keep this page open; it reloads by itself."}
                  </p>
                  {slow && (
                    <Button tone="quiet" size="lg" className="w-full mt-2" onClick={end}>
                      Stop waiting
                    </Button>
                  )}
                </div>
              ) : (
                update && (
                  <>
                    <p className="my-3 text-small text-dim">
                      {update.direct
                        ? "The lodge restarts for about a minute. Sessions keep running."
                        : "This is a new release line with migration steps. Ask a wolt to update the lodge."}{" "}
                      <a href={update.notes} target="_blank" rel="noreferrer" className="text-acc underline">
                        Release notes
                      </a>
                    </p>
                    {failed && <p className="text-small text-acc">Last try failed: {failed}</p>}
                    <div className="flex flex-col gap-2">
                      {update.direct && (
                        <Button tone="main" size="lg" onClick={() => void go()}>
                          Update now
                        </Button>
                      )}
                      <Button tone="quiet" size="lg" onClick={bye}>
                        Later
                      </Button>
                    </div>
                  </>
                )
              )}
            </>
          )}
        </Sheet>
      )}
    </section>
  );
}
