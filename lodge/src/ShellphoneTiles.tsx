import { ChatSummary, chatRowStyle } from "./SessionRows";
import { ThreadHat } from "./Threads";
import { ConnectRoom } from "./ConnectRoom";
import { createContext, useContext, useState } from "react";
import type { State } from "./room";
import { changeShellphone, revokeRoom } from "./shellphones";
import { LinkButton } from "./ui/Button";

export const RoomNavigation = createContext<((slug: string) => void) | null>(null);
export function ShellphoneTiles({ state, inChats, compact }: { state: State; inChats?: boolean; compact?: boolean }) {
  const navigate = useContext(RoomNavigation);
  const [error, setError] = useState("");
  if (!state.lodge || !state.shellphones?.length) return null;
  function change(slug: string, action: "on" | "off" | "forget" | "seen") {
    setError("");
    void changeShellphone(slug, action).catch(() => setError("Couldn’t update Shellphones. Try again."));
  }
  return (
    <>
      {state.shellphones.map((r) => (
        <section
          key={r.slug}
          className={
            r.paired ? (inChats ? "" : "bg-panel") : "rounded-card border border-line bg-panel p-4 shadow-card"
          }
        >
          {!r.paired ? (
            <ConnectRoom room={r} />
          ) : (
            <a
              className={chatRowStyle(
                typeof location !== "undefined" && new URLSearchParams(location.search).get("shellphone") === r.slug,
                compact,
              )}
              href={`/?shellphone=${encodeURIComponent(r.slug)}`}
              rel="noopener noreferrer"
              onClick={(e) => {
                if (navigate && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
                  e.preventDefault();
                  navigate(r.slug);
                }
                if (r.unread) change(r.slug, "seen");
              }}
            >
              <ThreadHat id={r.slug} className={compact ? "w-10 h-10 rounded-full" : "w-12 h-12 rounded-full"} />
              <ChatSummary
                compact={compact}
                title={r.host.split(".")[0].replace(/^./, (s) => s.toUpperCase())}
                badge="Shared room"
                line={r.host}
                fresh={r.unread}
              />
            </a>
          )}
          <details className="px-4 py-1 text-dim text-meta">
            <summary className="cursor-pointer">Room settings</summary>
            <div className="mt-3 flex justify-between gap-3">
              {r.available || r.alerts ? (
                <LinkButton onClick={() => change(r.slug, r.alerts ? "off" : "on")}>
                  {r.alerts ? "Mute alerts" : "Enable alerts"}
                </LinkButton>
              ) : (
                <span className="text-meta text-dim">Alerts unavailable</span>
              )}
              {r.paired ? (
                <LinkButton
                  onClick={() => {
                    if (
                      confirm(
                        `Disconnect ${r.host} from the Lodge? This stops Lodge access and alerts immediately. The room key can only be deleted if the room is online.`,
                      )
                    )
                      void revokeRoom(r.slug)
                        .then(() => location.reload())
                        .catch(() => setError("Couldn’t confirm revocation. Check the room connection."));
                  }}
                >
                  Disconnect
                </LinkButton>
              ) : (
                <LinkButton
                  onClick={() => {
                    if (confirm(`Remove ${r.host} from Home? The room will stay open.`)) change(r.slug, "forget");
                  }}
                >
                  Remove
                </LinkButton>
              )}
            </div>
          </details>
        </section>
      ))}
      {error && <p role="alert">{error}</p>}
    </>
  );
}
