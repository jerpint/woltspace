// A lodge phone's apps: the lodge's apps as a sheet. A running one opens in its own tab; ⋯ is where its owner
// starts, stops, restarts and shares it, and reads what it last wrote.
import { IconButton } from "./ui/Button";
import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, Ellipsis, X } from "lucide-react";
import { Sheet } from "./ui/Sheet";

// the apps sheet on the kit's Sheet, as it always looked: as tall as its list, a title and a ✕ on top
function AppsFrame({
  label,
  title,
  onClose,
  children,
}: {
  label: string;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  return (
    <Sheet label={label} onClose={onClose} z="var(--z-index-sheet)" size="fit" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-[5px] rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">{title}</b>
              <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-[calc(16px+env(safe-area-inset-bottom))]">
            {children}
          </div>
        </>
      )}
    </Sheet>
  );
}

export type LodgeApp = {
  name: string;
  description: string;
  emoji: string;
  keeper: string;
  running: boolean;
  url: string;
  path?: string;
  shared?: string;
};
// where an app opens: its link on the lodge's public address, or its path when the page is at the lodge's own address
export const appLink = (a: { url: string; path?: string }) => a.url || a.path || "";

type Change = "start" | "stop" | "restart" | "share" | "unshare";
const DOING: Record<Change, string> = {
  start: "Starting…",
  stop: "Stopping…",
  restart: "Restarting…",
  share: "Getting a public link…",
  unshare: "Taking the link back…",
};
const act =
  "h-10 px-3 rounded-xl border border-line bg-white text-ui font-semibold text-ink cursor-pointer active:opacity-70 disabled:opacity-45 disabled:cursor-default";

// one app, for its owner: what it is, whether it runs, and what can be done to it. Stopping asks first.
function AppDetail({
  app,
  onOpen,
  onChanged,
  onBack,
}: {
  app: LodgeApp;
  onOpen: (a: LodgeApp) => void;
  onChanged: (a: LodgeApp) => void;
  onBack: () => void;
}) {
  const [doing, setDoing] = useState<Change | "">(""),
    [note, setNote] = useState(""),
    [asking, setAsking] = useState(false);
  const [lines, setLines] = useState<string[] | null>(null);
  const change = async (what: Change) => {
    setDoing(what);
    setNote("");
    setAsking(false);
    try {
      const r = await fetch("/api/apps/change", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: app.name, change: what }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.app) onChanged(d.app);
      else setNote(d.error || "The lodge couldn't do that.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
    setDoing("");
  };
  const logs = async () => {
    setNote("");
    try {
      const r = await fetch(`/api/apps/logs?name=${encodeURIComponent(app.name)}`);
      const d = await r.json().catch(() => ({}));
      if (r.ok) setLines(d.lines || []);
      else setNote(d.error || "The lodge couldn't read them.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
  };
  const busy = !!doing,
    link = appLink(app);
  return (
    <div className="mt-1">
      <button
        type="button"
        onClick={onBack}
        className="inline-flex items-center gap-1 p-0 border-0 bg-transparent text-ui text-dim cursor-pointer"
      >
        <ChevronLeft size={16} />
        Apps
      </button>
      <div className="mt-2 flex items-center gap-2">
        <span className="text-[26px] leading-none">{app.emoji || "🧩"}</span>
        <b className="flex-1 min-w-0 truncate font-mono text-chat">{app.name}</b>
        <span className="flex-none text-label font-mono text-dim border border-line rounded px-1">
          {app.running ? "running" : "off"}
        </span>
      </div>
      {(app.description || app.keeper) && (
        <p className="mt-1 mb-0 text-small text-dim">{app.description || `${app.keeper}'s app`}</p>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {app.running && link && (
          <button
            type="button"
            className="h-10 px-4 rounded-xl border-0 bg-acc text-white text-ui font-semibold cursor-pointer active:opacity-80"
            onClick={() => onOpen(app)}
          >
            Open
          </button>
        )}
        {!app.running && (
          <button
            type="button"
            className="h-10 px-4 rounded-xl border-0 bg-acc text-white text-ui font-semibold cursor-pointer active:opacity-80 disabled:opacity-45"
            disabled={busy}
            onClick={() => change("start")}
          >
            Start
          </button>
        )}
        {app.running && (
          <button type="button" className={act} disabled={busy} onClick={() => change("restart")}>
            Restart
          </button>
        )}
        {app.running &&
          (asking ? (
            <button
              type="button"
              className="h-10 px-3 rounded-xl border border-acc bg-acc text-white text-ui font-semibold cursor-pointer"
              disabled={busy}
              onClick={() => change("stop")}
            >
              Stop?
            </button>
          ) : (
            <button type="button" className={act} disabled={busy} onClick={() => setAsking(true)}>
              Stop
            </button>
          ))}
        {app.running &&
          (app.shared ? (
            <button type="button" className={act} disabled={busy} onClick={() => change("unshare")}>
              Stop sharing
            </button>
          ) : (
            <button type="button" className={act} disabled={busy} onClick={() => change("share")}>
              Share
            </button>
          ))}
        <button type="button" className={act} onClick={logs}>
          Logs
        </button>
      </div>
      {doing && <p className="mt-2 mb-0 text-small text-dim">{DOING[doing]}</p>}
      {note && <p className="mt-2 mb-0 text-small text-acc">{note}</p>}
      {app.shared && (
        <p className="mt-2 mb-0 text-small text-dim break-all">
          Anyone with this link can open it:{" "}
          <a href={app.shared} target="_blank" rel="noopener noreferrer" className="text-acc">
            {app.shared}
          </a>
        </p>
      )}
      {lines && (
        <pre className="mt-3 mb-0 max-h-64 overflow-auto rounded-xl border border-line bg-white p-2.5 font-mono text-label leading-snug whitespace-pre-wrap break-all">
          {lines.length ? lines.join("\n") : "Nothing written yet."}
        </pre>
      )}
    </div>
  );
}

export function AppsSheet({ onOpen, onClose }: { onOpen: (a: LodgeApp) => void; onClose: () => void }) {
  const [list, setList] = useState<LodgeApp[] | null>(null),
    [err, setErr] = useState(false),
    [more, setMore] = useState("");
  const shown = list?.find((a) => a.name === more);
  useEffect(() => {
    let on = true;
    fetch("/api/apps")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d) => {
        if (on) setList(d.apps || []);
      })
      .catch(() => {
        if (on) setErr(true);
      });
    return () => {
      on = false;
    };
  }, []);
  return (
    <AppsFrame label="Apps" title="LODGE · APPS" onClose={onClose}>
      {err ? (
        <p className="text-ui text-dim">The lodge isn't answering.</p>
      ) : !list ? (
        <p className="text-ui text-dim">…</p>
      ) : !list.length ? (
        <p className="text-ui text-dim">No apps on this lodge yet.</p>
      ) : shown ? (
        <AppDetail
          app={shown}
          onOpen={onOpen}
          onBack={() => setMore("")}
          onChanged={(next) => setList((l) => (l || []).map((a) => (a.name === next.name ? next : a)))}
        />
      ) : (
        // a running app opens; one that is off, or has no link here, opens its controls instead
        <div className="grid grid-cols-2 gap-2.5 mt-1">
          {list.map((a) => (
            <div key={a.name} className="relative">
              <button
                type="button"
                onClick={() => (a.running && appLink(a) ? onOpen(a) : setMore(a.name))}
                className={`flex flex-col items-start gap-1 p-3 w-full h-full rounded-2xl border border-line bg-white text-left cursor-pointer active:scale-[.97] transition-transform ${a.running ? "" : "opacity-60"}`}
              >
                <span className="flex items-center gap-1.5 w-full pr-8">
                  <span className="text-[22px] leading-none">{a.emoji || "🧩"}</span>
                  {!a.running && (
                    <span className="ml-auto text-label font-mono text-dim border border-line rounded px-1">off</span>
                  )}
                </span>
                <b className="font-mono text-ui-lg truncate w-full">{a.name}</b>
                <span className="text-small text-dim leading-snug line-clamp-2">
                  {a.description || (a.keeper ? a.keeper + "'s app" : "")}
                </span>
              </button>
              <span className="absolute top-1.5 right-1.5">
                <IconButton
                  press="none"
                  label={`${a.name}: manage`}
                  size="md"
                  icon={<Ellipsis size={17} />}
                  onClick={() => setMore(a.name)}
                />
              </span>
            </div>
          ))}
        </div>
      )}
    </AppsFrame>
  );
}
