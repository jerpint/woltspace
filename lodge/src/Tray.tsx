// Lodge phone apps sheet: open running apps, or tap ⋯ to start/stop/restart, read logs, and set Where + Who tags.
import { Check, ChevronDown, ChevronLeft, ChevronUp, Ellipsis, TriangleAlert, X } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import {
  APP_DOING,
  type AppChange,
  appAccessIssue,
  appCardTags,
  appLink,
  CONFIRM_BUTTON,
  type CardTag,
  type ConfirmAction,
  canOpenApp,
  confirmParagraphs,
  EXPOSURE_LABEL,
  FIX_BOX_CLS,
  type LodgeApp,
  lodgeAccessIssue,
  NO_TUNNEL_NOTE,
  SHARING_OFF_NOTE,
  TAG_BTN_CLS,
  TAG_CHIP_CLS,
  TAG_STYLE,
  type TagTone,
} from "./apps";
import { Button, IconButton, LinkButton } from "./ui/Button";
import { Dialog } from "./ui/Dialog";
import { Chip, Section } from "./ui/parts";
import { Press } from "./ui/Press";
import { Sheet } from "./ui/Sheet";

const TagGlyph = ({ tone, on, size }: { tone: TagTone; on?: boolean; size: number }) =>
  tone === "warn" ? <TriangleAlert size={size} /> : on || tone === "ok" ? <Check size={size} /> : null;

const CardTagBadge = ({ tag }: { tag: CardTag }) => (
  <span className={`${TAG_CHIP_CLS} ${TAG_STYLE[tag.tone]}`}>
    <TagGlyph tone={tag.tone} size={10} />
    {tag.text}
  </span>
);

const AccessTag = (p: { on: boolean; tone: TagTone; disabled?: boolean; onClick: () => void; children: ReactNode }) => (
  <Press
    aria-pressed={p.on}
    disabled={p.disabled}
    onClick={p.onClick}
    className={`${TAG_BTN_CLS} ${TAG_STYLE[p.tone]}`}
  >
    <TagGlyph tone={p.tone} on={p.on} size={12} />
    {p.children}
  </Press>
);

const IssueToggle = ({ label, open, onToggle }: { label: string; open: boolean; onToggle: () => void }) => (
  <Press aria-expanded={open} onClick={onToggle} className={`${TAG_CHIP_CLS} cursor-pointer ${TAG_STYLE.warn}`}>
    <TriangleAlert size={11} />
    <span>{label}</span>
    {open ? <ChevronUp size={11} /> : <ChevronDown size={11} />}
  </Press>
);

function ExposureConfirm(p: { app: LodgeApp; what: ConfirmAction; onCancel: () => void; onConfirm: () => void }) {
  const copy = confirmParagraphs(p.app, p.what);
  return (
    <Dialog label="Are you sure?" onClose={p.onCancel} kind="window" className="w-full max-w-sm border border-line p-4">
      <div className="font-mono text-label font-semibold uppercase tracking-wider text-acc">
        {EXPOSURE_LABEL[p.what]} · {p.app.name}
      </div>
      <div className="mt-0.5 text-lead font-semibold text-ink">Are you sure?</div>
      <div className="mt-2 flex flex-col gap-1.5 text-ui text-ink-soft leading-snug">
        <p className="m-0">{copy.main}</p>
        {copy.extra && (
          <p className="m-0 rounded-field border border-acc-edge bg-acc-soft px-3 py-2 text-small text-ink">
            {copy.extra}
          </p>
        )}
      </div>
      <div className="flex gap-2 mt-4">
        <Button size="lg" tone="plain" onClick={p.onCancel} className="flex-1">
          Cancel
        </Button>
        <Button size="lg" tone="main" onClick={p.onConfirm} className="flex-1">
          {CONFIRM_BUTTON[p.what]}
        </Button>
      </div>
    </Dialog>
  );
}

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
  const [doing, setDoing] = useState<AppChange | "">(""),
    [note, setNote] = useState(""),
    [warn, setWarn] = useState(""),
    [asking, setAsking] = useState(false),
    [inviting, setInviting] = useState(false),
    [showFix, setShowFix] = useState(false),
    [guest, setGuest] = useState(""),
    [confirming, setConfirming] = useState<ConfirmAction | null>(null),
    [lines, setLines] = useState<string[] | null>(null);
  const shares = app.shares || [],
    guests = shares.length || (app.guests ?? 0),
    cf = Boolean(app.cloudflare || app.shared),
    ts = Boolean(app.tailnet),
    localOnly = !cf && !ts,
    isPrivate = cf && !app.shared && guests === 0,
    isShared = cf && !app.shared && guests > 0,
    isPublic = Boolean(app.shared),
    issue = appAccessIssue(app),
    busy = !!doing;
  const askConfirm = (what: ConfirmAction) => {
    setNote("");
    setWarn("");
    setAsking(false);
    setConfirming(what);
  };
  const change = async (what: AppChange, entry?: string): Promise<boolean> => {
    setDoing(what);
    setNote("");
    setWarn("");
    setAsking(false);
    let ok = false;
    try {
      const body = entry !== undefined ? { name: app.name, change: what, entry } : { name: app.name, change: what };
      const r = await fetch("/api/apps/change", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const d = await r.json().catch(() => ({}));
      if (d.app) {
        onChanged(d.app);
        window.dispatchEvent(new Event("apps:refresh"));
      }
      if (r.ok && d.app) {
        ok = true;
        if (d.warning) setWarn(String(d.warning));
      } else setNote(d.error || "The lodge couldn't do that.");
    } catch {
      setNote("Couldn't reach the lodge. Try again.");
    }
    setDoing("");
    return ok;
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
  const submitInvite = async (e: FormEvent) => {
    e.preventDefault();
    const who = guest.trim();
    if (who && !busy && (await change("invite", who))) setGuest("");
  };
  const onCloudflare = () => {
    if (cf) change("cloudflare_off");
    else if (!app.tunnel_domain) setNote(NO_TUNNEL_NOTE);
    else askConfirm("cloudflare_on");
  };
  const onPrivate = () => {
    if (!cf) {
      if (!app.tunnel_domain) setNote(NO_TUNNEL_NOTE);
      else askConfirm("private_on");
      return;
    }
    if (guests > 0) askConfirm("clear_shares");
    else if (app.shared) change("unshare");
  };
  const onShared = async () => {
    if (!app.tunnel_domain) return setNote(NO_TUNNEL_NOTE);
    if (!cf) {
      setInviting(true);
      return askConfirm("cloudflare_on");
    }
    if (!app.access_ready) return setShowFix(true);
    if (app.shared) {
      if (await change("unshare")) setInviting(true);
      return;
    }
    setInviting((v) => !v);
  };
  const onPublic = () => {
    if (app.shared) change("unshare");
    else if (app.sharing_enabled === false) setNote(SHARING_OFF_NOTE);
    else if (!app.running) setNote("Start the app first to make it public.");
    else askConfirm("share");
  };
  const openHref = app.access_ready ? app.app_url : appLink(app) || app.app_url;
  const cfAddr = cf && !app.shared && app.app_url && openHref ? app.app_url : "";
  const whereTags: [string, boolean, TagTone, () => void][] = [
    ["Cloudflare", cf, cf ? (issue ? "warn" : "ok") : "off", onCloudflare],
    ["Tailscale", ts, ts ? "ok" : "off", () => (ts ? change("tailnet_off") : askConfirm("tailnet_on"))],
    ["Local only", localOnly, localOnly ? "local" : "off", () => !localOnly && change("local")],
  ];
  const whoTags: [string, boolean, TagTone, () => void][] = [
    ["Private", isPrivate, isPrivate ? "ok" : "off", onPrivate],
    [guests > 0 ? `Shared · ${guests}` : "Shared", isShared, isShared ? "ok" : "off", onShared],
    ["Public", isPublic, isPublic ? "public" : "off", onPublic],
  ];
  const tagRows: [string, boolean, typeof whereTags][] = [
    ["Where", true, whereTags],
    ["Who", cf, whoTags],
  ];
  return (
    <div className="mt-1">
      <LinkButton tone="quiet" onClick={onBack} icon={<ChevronLeft size={16} />}>
        Apps
      </LinkButton>
      <div className="mt-2 flex items-center gap-2">
        <span className="text-lead leading-none">{app.emoji || "🧩"}</span>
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
        {!app.running ? (
          <Button size="tool" tone="main" disabled={busy} onClick={() => change("start")}>
            Start
          </Button>
        ) : (
          <>
            <Button size="tool" tone="plain" disabled={busy} onClick={() => change("restart")}>
              Restart
            </Button>
            <Button
              size="tool"
              tone={asking ? "main" : "plain"}
              press={asking ? "none" : undefined}
              disabled={busy}
              onClick={() => (asking ? change("stop") : setAsking(true))}
            >
              {asking ? "Stop?" : "Stop"}
            </Button>
          </>
        )}
        <Button size="tool" tone="plain" onClick={logs}>
          Logs
        </Button>
      </div>
      {doing && <p className="mt-2 mb-0 text-small text-dim">{APP_DOING[doing]}</p>}
      {warn && (
        <p className="mt-2 mb-0 rounded-field border border-acc-edge bg-acc-soft px-3 py-2 text-small text-ink">
          {warn}
        </p>
      )}
      {note && <p className="mt-2 mb-0 text-small text-acc">{note}</p>}
      <Section
        title="Access"
        aside={
          issue ? <IssueToggle label={issue.label} open={showFix} onToggle={() => setShowFix((v) => !v)} /> : undefined
        }
      >
        {issue && showFix && <p className={FIX_BOX_CLS}>{issue.fix}</p>}
        <div className="flex flex-col gap-2 mt-1.5">
          {tagRows.map(([heading, active, items]) => (
            <div key={heading} className={`flex items-center gap-2 flex-wrap ${active ? "" : "opacity-75"}`}>
              <span className="w-12 flex-none font-mono text-tag uppercase tracking-wider text-dim">{heading}</span>
              <div className="flex-1 min-w-0 flex flex-wrap gap-1.5">
                {items.map(([text, on, tone, act]) => (
                  <AccessTag key={heading + text} on={on} tone={tone} disabled={busy} onClick={act}>
                    {text}
                  </AccessTag>
                ))}
              </div>
            </div>
          ))}
        </div>
        {!cf && guests > 0 && (
          <div className="mt-2">
            <Chip>
              {guests} saved guest{guests === 1 ? "" : "s"} paused
            </Chip>
          </div>
        )}
        {cf && isPublic && app.shared && (
          <div className="mt-2.5 pt-2 border-t border-line flex items-center justify-between gap-2">
            <a
              href={app.shared}
              target="_blank"
              rel="noopener noreferrer"
              className="font-mono text-small text-acc truncate"
            >
              {app.shared}
            </a>
            <LinkButton tone="quiet" disabled={busy} onClick={() => change("unshare")}>
              End link
            </LinkButton>
          </div>
        )}
        {cf && !app.shared && (guests > 0 || (inviting && app.access_ready)) && (
          <div className="mt-2.5 pt-2.5 border-t border-line flex flex-col gap-2">
            {shares.length > 0 && (
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex flex-wrap gap-1.5">
                  {shares.map((entry) => (
                    <Chip key={entry}>
                      <span>{entry}</span>
                      <IconButton
                        press="none"
                        size="xs"
                        label={`Remove ${entry}`}
                        icon={<X size={12} />}
                        disabled={busy}
                        onClick={() => change("revoke", entry)}
                      />
                    </Chip>
                  ))}
                </div>
                {app.access_ready && (
                  <LinkButton tone="quiet" disabled={busy} onClick={() => change("sync_shares")}>
                    Sync
                  </LinkButton>
                )}
              </div>
            )}
            {app.access_ready && (
              <form onSubmit={submitInvite} className="flex items-center gap-1.5">
                <input
                  type="text"
                  value={guest}
                  onChange={(e) => setGuest(e.target.value)}
                  aria-label="Invite email or @domain"
                  placeholder="sam@example.com or @team.org"
                  disabled={busy}
                  className="flex-1 min-w-0 h-9 px-2.5 rounded-field border border-line bg-surface font-mono text-small text-ink"
                />
                <Button size="tool" tone="main" type="submit" disabled={busy || !guest.trim()}>
                  Invite
                </Button>
              </form>
            )}
          </div>
        )}
      </Section>
      {(cfAddr || (ts && app.port)) && (
        <Section title="Where it lives">
          <div className="flex flex-col gap-1 text-small">
            {cfAddr && (
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-dim">Cloudflare</span>
                <a href={openHref} target="_blank" rel="noopener noreferrer" className="font-mono text-acc break-all">
                  {cfAddr}
                </a>
              </div>
            )}
            {Boolean(ts && app.port) && (
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-dim">Tailscale port</span>
                <span className="font-mono text-ink">:{app.port}</span>
              </div>
            )}
          </div>
        </Section>
      )}
      {confirming && (
        <ExposureConfirm
          app={app}
          what={confirming}
          onCancel={() => setConfirming(null)}
          onConfirm={async () => {
            const what = confirming;
            setConfirming(null);
            if (what === "private_on") {
              if (guests > 0 && !(await change("clear_shares"))) return;
              await change("cloudflare_on");
              return;
            }
            if (what === "clear_shares") {
              if (app.shared && !(await change("unshare"))) return;
              await change("clear_shares");
              return;
            }
            if (what === "share" && !cf && !(await change("cloudflare_on"))) return;
            await change(what);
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
    [more, setMore] = useState(""),
    [showListFix, setShowListFix] = useState(false);
  const shown = list?.find((a) => a.name === more);
  const listIssue = list && !shown ? lodgeAccessIssue(list) : null;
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
    <Sheet label="Apps" onClose={onClose} z="var(--z-index-sheet)" size="fit" bare still>
      {() => (
        <>
          <div className="flex-none px-4 pt-2">
            <div className="w-10 h-1 rounded-full bg-line mx-auto mb-1" />
            <div className="flex items-center">
              <b className="flex-1 font-mono text-ui text-dim tracking-wide">LODGE · APPS</b>
              <IconButton press="none" label="Close" size="md" icon={<X size={18} />} onClick={onClose} />
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-[calc(16px+env(safe-area-inset-bottom))]">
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
              <>
                {listIssue && (
                  <div className="mt-1 mb-2">
                    <IssueToggle
                      label={listIssue.label}
                      open={showListFix}
                      onToggle={() => setShowListFix((v) => !v)}
                    />
                    {showListFix && <p className={FIX_BOX_CLS}>{listIssue.fix}</p>}
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2.5 mt-1">
                  {list.map((a) => (
                    <div key={a.name} className="relative">
                      <button
                        type="button"
                        onClick={() => (canOpenApp(a) ? onOpen(a) : setMore(a.name))}
                        className={`flex flex-col items-start gap-1 p-3 w-full h-full rounded-2xl border border-line bg-surface text-left cursor-pointer active:scale-95 transition-transform ${a.running ? "" : "opacity-60"}`}
                      >
                        <span className="flex items-center gap-1.5 w-full pr-8">
                          <span className="text-lead leading-none">{a.emoji || "🧩"}</span>
                          {!a.running && (
                            <span className="ml-auto text-label font-mono text-dim border border-line rounded px-1">
                              off
                            </span>
                          )}
                        </span>
                        <b className="font-mono text-ui-lg truncate w-full">{a.name}</b>
                        <span className="text-small text-dim leading-snug line-clamp-2">
                          {a.description || (a.keeper ? `${a.keeper}'s app` : "")}
                        </span>
                        <span className="mt-auto pt-1 flex flex-wrap gap-1 w-full">
                          {appCardTags(a).map((tag) => (
                            <CardTagBadge key={tag.text} tag={tag} />
                          ))}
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
              </>
            )}
          </div>
        </>
      )}
    </Sheet>
  );
}
