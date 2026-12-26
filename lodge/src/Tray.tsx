// A lodge phone's apps: the lodge's apps as a sheet. A running one opens in its own tab; ⋯ is where its owner
// starts, stops, restarts and shares it, chooses where it answers, and reads what it last wrote.
import { Button, IconButton, LinkButton } from "./ui/Button";
import { useEffect, useState, type ReactNode } from "react";
import { ChevronLeft, Ellipsis, X } from "lucide-react";
import { canOpenApp, type LodgeApp } from "./apps";
import { Dialog } from "./ui/Dialog";
import { Section } from "./ui/parts";
import { Pill } from "./ui/Pill";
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

// where an app answers, in one short line for its card
const cardReach = (a: LodgeApp) => {
  const cf = a.cloudflare || a.shared;
  if (a.tailnet && cf) return a.shared ? "tailscale · public" : "tailscale · cloudflare";
  if (a.tailnet) return a.port ? `tailscale :${a.port}` : "tailscale";
  if (cf) return a.shared ? "public link" : a.guests ? `cloudflare · +${a.guests}` : "cloudflare";
  return "local only";
};

type ExposureOn = "tailnet_on" | "cloudflare_on" | "share";
type Change = "start" | "stop" | "restart" | "unshare" | "local" | "tailnet_off" | "cloudflare_off" | ExposureOn;
const DOING: Record<Change, string> = {
  start: "Starting…",
  stop: "Stopping…",
  restart: "Restarting…",
  share: "Getting a public link…",
  unshare: "Taking the link back…",
  local: "Closing outside access…",
  tailnet_on: "Turning on Tailscale…",
  tailnet_off: "Turning off Tailscale…",
  cloudflare_on: "Turning on Cloudflare…",
  cloudflare_off: "Turning off Cloudflare…",
};

const EXPOSURE_LABEL: Record<ExposureOn, string> = {
  tailnet_on: "Tailscale",
  cloudflare_on: "Cloudflare",
  share: "Public link",
};

// Turning an outside switch ON widens who can reach the app, so ask first in a centered window over the sheet.
function ExposureConfirm({
  app,
  what,
  onCancel,
  onConfirm,
}: {
  app: LodgeApp;
  what: ExposureOn;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const guests = app.guests ?? 0;
  return (
    <Dialog label="Are you sure?" onClose={onCancel} kind="window" className="w-full max-w-sm border border-line p-4">
      <div className="font-mono text-label font-semibold uppercase tracking-wider text-acc">
        {EXPOSURE_LABEL[what]} · {app.name}
      </div>
      <div className="mt-0.5 text-lead font-semibold text-ink">Are you sure?</div>
      <div className="mt-2 flex flex-col gap-1.5 text-ui text-ink-soft leading-snug">
        {what === "tailnet_on" && (
          <>
            <p className="m-0">
              Anyone on your Tailscale network can open <span className="font-mono text-ink">{app.name}</span>
              {app.port ? (
                <>
                  {" "}
                  at <span className="font-mono text-ink">:{app.port}</span>
                </>
              ) : null}{" "}
              without signing in.
            </p>
            <p className="m-0">
              Apps on the same Tailscale name share cookies, and host{" "}
              <span className="font-mono text-ink">
                {app.port ? `tailscale serve --https=${app.port}` : "tailscale serve"}
              </span>{" "}
              must forward {app.port ? "to the lodge" : "its port to the lodge"}.
            </p>
          </>
        )}
        {what === "cloudflare_on" && (
          <>
            <p className="m-0">
              <span className="font-mono text-ink">{app.name}</span> becomes reachable at its Cloudflare address for
              whoever can open this Lodge.
            </p>
            {guests > 0 && (
              <p className="m-0 rounded-field border border-acc-edge bg-acc-soft px-3 py-2 text-small text-ink">
                {guests} saved guest{guests === 1 ? "" : "s"} will also regain access right away.
              </p>
            )}
          </>
        )}
        {what === "share" && (
          <p className="m-0">
            Anyone on the internet with the link will be able to open{" "}
            <span className="font-mono text-ink">{app.name}</span> without signing in.
          </p>
        )}
      </div>
      <div className="flex gap-2 mt-4">
        <Button size="lg" tone="plain" onClick={onCancel} className="flex-1">
          Cancel
        </Button>
        <Button size="lg" tone="main" onClick={onConfirm} className="flex-1">
          {what === "share" ? "Share link" : "Turn on"}
        </Button>
      </div>
    </Dialog>
  );
}
// one app, for its owner: what it is, whether it runs, what can be done to it and where it answers. Stopping asks first.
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
    [asking, setAsking] = useState(false),
    [confirming, setConfirming] = useState<ExposureOn | null>(null);
  const [lines, setLines] = useState<string[] | null>(null);
  const askExposure = (what: ExposureOn) => {
    setNote("");
    setAsking(false);
    setConfirming(what);
  };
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
      if (r.ok && d.app) {
        onChanged(d.app);
        window.dispatchEvent(new Event("apps:refresh")); // the wolt's card keeps its own list (Profile.tsx)
      } else setNote(d.error || "The lodge couldn't do that.");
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
    cf = Boolean(app.cloudflare || app.shared),
    ts = Boolean(app.tailnet),
    localOnly = !cf && !ts;
  return (
    <div className="mt-1">
      <LinkButton tone="quiet" onClick={onBack} icon={<ChevronLeft size={16} />}>
        Apps
      </LinkButton>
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
        {canOpenApp(app) && (
          <Button size="tool" tone="main" onClick={() => onOpen(app)}>
            Open
          </Button>
        )}
        {!app.running && (
          <Button size="tool" tone="main" disabled={busy} onClick={() => change("start")}>
            Start
          </Button>
        )}
        {app.running && (
          <Button size="tool" tone="plain" disabled={busy} onClick={() => change("restart")}>
            Restart
          </Button>
        )}
        {app.running &&
          (asking ? (
            <Button size="tool" tone="main" press="none" disabled={busy} onClick={() => change("stop")}>
              Stop?
            </Button>
          ) : (
            <Button size="tool" tone="plain" disabled={busy} onClick={() => setAsking(true)}>
              Stop
            </Button>
          ))}
        <Button size="tool" tone="plain" onClick={logs}>
          Logs
        </Button>
      </div>
      {doing && <p className="mt-2 mb-0 text-small text-dim">{DOING[doing]}</p>}
      {note && <p className="mt-2 mb-0 text-small text-acc">{note}</p>}
      <Section title="Reach">
        <div className="flex flex-wrap gap-1.5">
          <Pill size="lg" on={localOnly} disabled={busy} onClick={() => !localOnly && change("local")}>
            Local only
          </Pill>
          <Pill
            size="lg"
            on={ts}
            disabled={busy}
            onClick={() => (ts ? change("tailnet_off") : askExposure("tailnet_on"))}
          >
            Tailscale
          </Pill>
          <Pill
            size="lg"
            on={cf}
            disabled={busy}
            onClick={() => (cf ? change("cloudflare_off") : askExposure("cloudflare_on"))}
          >
            Cloudflare
          </Pill>
        </div>
        <div className="mt-2 flex flex-col gap-1.5 text-small text-dim">
          {localOnly && <p className="m-0">Only on this computer (.localhost).</p>}
          {ts && (
            <p className="m-0">
              Tailscale: answers on your tailnet name
              {app.port ? (
                <>
                  {" "}
                  at <span className="font-mono text-ink">:{app.port}</span> when host{" "}
                  <span className="font-mono text-ink">tailscale serve --https={app.port}</span> forwards to the lodge.
                </>
              ) : (
                <>
                  {" "}
                  when host <span className="font-mono text-ink">tailscale serve</span> forwards its port to the lodge.
                </>
              )}
            </p>
          )}
          {!cf && (app.guests ?? 0) > 0 && (
            <p className="m-0">
              {app.guests} saved guest{app.guests === 1 ? "" : "s"} will regain access if you turn Cloudflare back on.
            </p>
          )}
          {cf && app.shared && (
            <>
              <p className="m-0 break-all">
                Anyone with this link can open it:{" "}
                <a href={app.shared} target="_blank" rel="noopener noreferrer" className="text-acc">
                  {app.shared}
                </a>
              </p>
              <div>
                <Button size="tool" tone="plain" disabled={busy} onClick={() => change("unshare")}>
                  Stop sharing
                </Button>
              </div>
            </>
          )}
          {cf && !app.shared && (
            <>
              <p className="m-0">
                Cloudflare: whoever can open this Lodge
                {app.guests ? `, plus ${app.guests} guest${app.guests === 1 ? "" : "s"}` : ""}.
              </p>
              {app.running && (
                <div>
                  <Button size="tool" tone="plain" disabled={busy} onClick={() => askExposure("share")}>
                    Share
                  </Button>
                </div>
              )}
            </>
          )}
        </div>
      </Section>
      {confirming && (
        <ExposureConfirm
          app={app}
          what={confirming}
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            const what = confirming;
            setConfirming(null);
            change(what);
          }}
        />
      )}
      {lines && (
        <pre className="mt-3 mb-0 max-h-64 overflow-auto rounded-xl border border-line bg-surface p-2.5 font-mono text-label leading-snug whitespace-pre-wrap break-all">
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
                onClick={() => (canOpenApp(a) ? onOpen(a) : setMore(a.name))}
                className={`flex flex-col items-start gap-1 p-3 w-full h-full rounded-2xl border border-line bg-surface text-left cursor-pointer active:scale-[.97] transition-transform ${a.running ? "" : "opacity-60"}`}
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
                <span
                  className={`mt-auto pt-1 font-mono text-label truncate w-full ${a.shared ? "text-acc" : "text-dim"}`}
                >
                  {cardReach(a)}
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
