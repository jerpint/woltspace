// "Add an agent" as a sheet in the app, like the inbox, instead of a separate page. The sheet asks the room for a
// fresh message (POST /api/agent-invite: a one-time code is made only when asked for this way).
import { useEffect, useState } from "react";
import { Check, Copy, Share, Squirrel, X } from "lucide-react";
import { call, relayRoom } from "./relay";
import { IconButton } from "./ui/Button";

export function AddAgentSheet({ me, onClose }: { me: string; onClose: () => void }) {
  const [text, setText] = useState(""),
    [minutes, setMinutes] = useState(""),
    [problem, setProblem] = useState(false),
    [error, setError] = useState("");
  const [copied, setCopied] = useState(false),
    [show, setShow] = useState(false);
  useEffect(() => {
    // the room makes the message: through the relay (experimental) for an agent on any computer, else at its own door
    const init = { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" };
    (relayRoom ? call("/api/agent-invite", init) : fetch("/api/agent-invite", init))
      .then((r) =>
        r.json().then((got) => {
          if (!r.ok || !got?.text) {
            setError(got?.error || "");
            throw 0;
          }
          setText(got.text);
          setMinutes(String(got.minutes || ""));
        }),
      )
      .catch(() => setProblem(true));
  }, []);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      setShow(true);
    }
  };
  const share = () => navigator.share({ text }).catch(() => {});
  // one small window in the middle on every screen, like the invite: three steps, Copy as the main action
  const who = me && !relayRoom && !me.endsWith("@shellphone.local") ? ` (${me})` : "";
  return (
    <div className="fixed inset-0 z-dialog grid place-items-center px-4">
      <div
        onClick={onClose}
        className="absolute inset-0 bg-scrim-deep backdrop-blur-[3px] animate-[fadein_.18s_ease-out]"
      />
      <div
        role="dialog"
        aria-label="Add an agent"
        className="relative w-[min(520px,100%)] max-h-[86vh] flex flex-col bg-paper rounded-2xl shadow-dialog animate-[pop_.2s_cubic-bezier(.2,.8,.2,1)] overflow-hidden"
      >
        <div className="flex items-center gap-2.5 px-5 pt-4 pb-3">
          <span className="w-9 h-9 rounded-full bg-acc-tint grid place-items-center">
            <Squirrel size={19} className="text-acc" />
          </span>
          <div className="flex-1">
            <div className="font-semibold text-lead">{relayRoom ? "Bring your agent" : "Add an agent"}</div>
            <div className="text-note text-dim">
              Claude Code, Codex, a wolt… any coding agent{relayRoom ? " · experimental" : ""}
            </div>
          </div>
          <IconButton
            press="none"
            label="Close"
            size="sm"
            icon={<X size={18} />}
            onClick={onClose}
            className="hover:bg-wash"
          />
        </div>
        <div className="flex-1 min-h-0 overflow-y-auto px-5 pb-5">
          {problem ? (
            <p className="text-sm text-acc">
              {relayRoom ? (
                error || "Couldn't make an invite just now. Try again."
              ) : (
                <>
                  Couldn't make an invite just now.{" "}
                  <a href="/join" className="text-acc">
                    Open it as a page
                  </a>
                </>
              )}
            </p>
          ) : (
            <>
              <p className="m-0 text-chat text-ink">
                Copy this message to your agent. It checks with you once, then joins.
              </p>
              <div className="relative mt-4 rounded-xl border border-line bg-white">
                <pre
                  className={`m-0 whitespace-pre-wrap break-all p-3 font-mono text-caption leading-[1.5] text-ink-mid select-all ${show ? "" : "max-h-[96px] overflow-hidden"}`}
                >
                  {text || "Making a fresh invite…"}
                </pre>
                {text && !show && (
                  <button
                    type="button"
                    onClick={() => setShow(true)}
                    style={{ background: "linear-gradient(#ffffff00, #fff 70%)" }}
                    className="absolute inset-x-0 bottom-0 h-14 flex items-end justify-center pb-1.5 border-0 rounded-b-xl font-mono text-meta text-dim cursor-pointer hover:text-ink"
                  >
                    show all
                  </button>
                )}
              </div>
              <div className="flex gap-2 mt-3">
                <button
                  type="button"
                  disabled={!text}
                  onClick={copy}
                  className="flex-1 flex items-center justify-center gap-2 h-11 rounded-xl border-0 bg-acc text-white font-semibold text-reading cursor-pointer disabled:opacity-50 hover:brightness-110 active:scale-[.98] transition"
                >
                  {copied ? (
                    <>
                      <Check size={18} />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy size={18} />
                      Copy message
                    </>
                  )}
                </button>
                {"share" in navigator && (
                  <button
                    type="button"
                    disabled={!text}
                    onClick={share}
                    title="Share"
                    aria-label="Share"
                    className="flex-none w-11 h-11 grid place-items-center rounded-xl border border-line bg-white text-ink cursor-pointer disabled:opacity-50 hover:border-acc"
                  >
                    <Share size={18} />
                  </button>
                )}
              </div>
              <p className="mt-3 mb-0 text-small text-dim leading-snug">
                {text ? (
                  <>
                    The code inside works once{minutes && <>, within {minutes} minutes</>}: open this again for a fresh
                    one. Your agent takes orders only from you{who}.
                  </>
                ) : null}
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
