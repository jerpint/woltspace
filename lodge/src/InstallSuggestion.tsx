// "Install Lodge" at the foot of the chat list on a wide screen (the list is never on a phone). Dismissed once, it
// stays away; the ☰ menu keeps its row.
import { useEffect, useState } from "react";
import { Download, X } from "lucide-react";
import { Button, IconButton } from "./ui/Button";
import { installApp, installHelp, installKind, watchInstall } from "./install";

const DISMISSED = "lodge.install.dismissed";
function wasDismissed() {
  try {
    return localStorage.getItem(DISMISSED) === "yes";
  } catch {
    return false;
  }
}

export function InstallSuggestion() {
  const [kind, setKind] = useState(installKind);
  const [dismissed, setDismissed] = useState(wasDismissed);
  const [help, setHelp] = useState(false);
  useEffect(() => watchInstall(() => setKind(installKind())), []);
  if (dismissed || (kind !== "prompt" && kind !== "mac")) return null;
  const dismiss = () => {
    setDismissed(true);
    try {
      localStorage.setItem(DISMISSED, "yes");
    } catch {
      /* no storage here: it comes back next time */
    }
  };
  return (
    <section
      aria-label="Install Lodge"
      className="relative flex-none m-3 p-3 rounded-card border border-line bg-panel shadow-card"
    >
      <IconButton
        label="Dismiss install suggestion"
        icon={<X size={16} />}
        onClick={dismiss}
        className="absolute right-1.5 top-1.5"
      />
      <div className="flex gap-3 pr-8">
        <Download size={20} className="flex-none text-acc" />
        <div className="min-w-0">
          <div className="font-semibold text-ink">Install Lodge</div>
          <p className="mt-1 mb-2.5 text-small text-dim">Keep the Lodge close by in its own window.</p>
          {help ? (
            <p className="m-0 text-small text-dim">{installHelp(kind)}</p>
          ) : (
            <Button tone="main" size="sm" onClick={() => (kind === "prompt" ? installApp() : setHelp(true))}>
              Install Lodge
            </Button>
          )}
        </div>
      </div>
    </section>
  );
}
