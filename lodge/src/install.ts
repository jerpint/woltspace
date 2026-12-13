// Installing the Lodge as an app. Chrome and Edge offer a one-use prompt (`beforeinstallprompt`) early, whether or not
// anything is showing yet, so it is caught here at load; Safari offers none, so it gets a line saying how.
type InstallPrompt = Event & { prompt: () => Promise<unknown> };
export type InstallKind = "prompt" | "ios" | "mac" | null;

let pending: InstallPrompt | null = null;
const listeners = new Set<() => void>();
const changed = () => {
  for (const listener of listeners) listener();
};
if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault(); // keep it for our own button instead of the browser's bar
    pending = event as InstallPrompt;
    changed();
  });
  window.addEventListener("appinstalled", () => {
    pending = null;
    changed();
  });
}

export function watchInstall(listener: () => void) {
  listeners.add(listener);
  const mode = window.matchMedia?.("(display-mode: standalone)");
  mode?.addEventListener?.("change", listener);
  return () => {
    listeners.delete(listener);
    mode?.removeEventListener?.("change", listener);
  };
}

// null: nothing to offer (already the installed app, or a browser we can't help).
export function installKind(): InstallKind {
  const standalone =
    window.matchMedia?.("(display-mode: standalone)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone;
  if (standalone) return null;
  if (pending) return "prompt";
  const ua = navigator.userAgent;
  // an iPad says Macintosh but has a touch screen
  if (/iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1)) return "ios";
  if (/Macintosh/.test(ua) && /Safari/.test(ua) && !/Chrome|Chromium|CriOS|Edg|OPR|Firefox|FxiOS/.test(ua))
    return "mac";
  return null;
}

export const installHelp = (kind: InstallKind) =>
  kind === "ios"
    ? "In Safari, tap Share, then Add to Home Screen. Open the new icon to use the Lodge."
    : "In Safari, choose File → Add to Dock, then choose Add.";

// The prompt can be used once, and only from a click: call this straight from the button's handler.
export function installApp() {
  const event = pending;
  if (!event) return;
  pending = null;
  changed();
  void event.prompt().catch(() => {});
}
