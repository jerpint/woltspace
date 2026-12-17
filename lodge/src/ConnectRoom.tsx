import { useEffect, useState } from "react";
import { pairRoom, type Shortcut } from "./shellphones";
import { LinkButton } from "./ui/Button";

export function ConnectRoom({ room }: { room: Shortcut }) {
  const [copied, setCopied] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { slug, host } = room;
  const label = host.split(".")[0];
  async function start() {
    setCopied("");
    setBusy(true);
    setError("");
    try {
      setCode((await pairRoom(slug, "start")).code);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t connect.");
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!code) return;
    let alive = true;
    let timer = window.setTimeout(check, 2500);
    async function check() {
      try {
        const result = await pairRoom(slug, "check");
        if (!alive) return;
        if (result.connected) {
          location.reload();
          return;
        }
        timer = window.setTimeout(check, 2500);
      } catch (e) {
        if (alive) {
          setError(e instanceof Error ? e.message : "Couldn’t connect.");
          setCode("");
        }
      }
    }
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [code, slug]);
  return (
    <div>
      <strong className="block break-all text-reading">{host}</strong>
      {code ? (
        <div role="status">
          <p className="my-2 font-mono text-lead text-acc select-all">{code}</p>
          <LinkButton
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(code);
                setCopied("Copied");
              } catch {
                setCopied("Select the code above to copy it");
              }
            }}
          >
            Copy code
          </LinkButton>{" "}
          <span>{copied}</span>
          <p className="text-body">
            In {label}, open the menu, choose Connected Lodges and approve this code within three minutes. Keep this
            page open.
          </p>
        </div>
      ) : (
        <LinkButton
          onClick={() => {
            if (!busy) void start();
          }}
        >
          {busy ? "Connecting…" : `Connect ${label.charAt(0).toUpperCase()}${label.slice(1)}`}
        </LinkButton>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
