// The lodge's apps as the page knows them: what /api/apps says of one, and when it can be opened from here.
export type AccessStatus = "ok" | "pending" | "expired" | "unset" | "invalid";
export type ExposureOn = "tailnet_on" | "cloudflare_on" | "share";
export type ConfirmAction = ExposureOn | "private_on" | "clear_shares";
export type AppChange =
  | "start"
  | "stop"
  | "restart"
  | "unshare"
  | "local"
  | "tailnet_off"
  | "cloudflare_off"
  | "invite"
  | "revoke"
  | "sync_shares"
  | "clear_shares"
  | ExposureOn;

export type TagTone = "ok" | "warn" | "public" | "local" | "off";
export type CardTag = { text: string; tone: Exclude<TagTone, "off"> };
export type AccessIssue = { label: string; cardTag: string; fix: string };

export const TAG_STYLE: Record<TagTone, string> = {
  ok: "border-working bg-panel text-working-ink",
  warn: "border-dashed border-waiting bg-waiting-line text-ink",
  public: "border-acc bg-acc text-white",
  local: "border-line-deep bg-highlight text-ink",
  off: "border-line bg-surface text-dim hover:border-line-deep hover:text-ink",
};
export const TAG_BTN_CLS =
  "inline-flex items-center gap-1.5 h-8 px-2.5 rounded-full border font-mono text-small font-semibold whitespace-nowrap cursor-pointer disabled:opacity-50";
export const TAG_CHIP_CLS =
  "inline-flex items-center gap-1 px-2 py-0.5 rounded-full border font-mono text-tag font-semibold whitespace-nowrap";
export const FIX_BOX_CLS =
  "mt-1.5 mb-2 rounded-field border border-dashed border-waiting bg-waiting-line px-2.5 py-2 text-small text-ink leading-snug";

export const APP_DOING: Record<AppChange, string> = {
  start: "Starting…",
  stop: "Stopping…",
  restart: "Restarting…",
  share: "Opening public access…",
  unshare: "Ending public access…",
  local: "Switching to Local only…",
  tailnet_on: "Turning on Tailscale…",
  tailnet_off: "Turning off Tailscale…",
  cloudflare_on: "Turning on Cloudflare…",
  cloudflare_off: "Turning off Cloudflare…",
  invite: "Inviting…",
  revoke: "Removing guest…",
  sync_shares: "Syncing guests…",
  clear_shares: "Clearing guests…",
};

export const EXPOSURE_LABEL: Record<ConfirmAction, string> = {
  tailnet_on: "Tailscale",
  cloudflare_on: "Cloudflare",
  private_on: "Private",
  share: "Public",
  clear_shares: "Private",
};

export const CONFIRM_BUTTON: Record<ConfirmAction, string> = {
  tailnet_on: "Turn on",
  cloudflare_on: "Turn on",
  private_on: "Turn on",
  share: "Make public",
  clear_shares: "Remove guests",
};

export const SHARING_OFF_NOTE = "Public access is switched off on this lodge. Ask a wolt: turn on public app links.";

export const NO_TUNNEL_NOTE = "Cloudflare access isn't set up yet. Ask a wolt: set up phone access for my lodge.";

export type LodgeApp = {
  name: string;
  description: string;
  emoji: string;
  keeper: string;
  running: boolean;
  url: string;
  path?: string;
  shared?: string;
  port?: number;
  cloudflare?: boolean;
  tailnet?: boolean;
  local_locked?: boolean;
  guests?: number;
  shares?: string[];
  tunnel_domain?: string;
  app_url?: string;
  access_status?: AccessStatus;
  access_ready?: boolean;
  dns_ok?: boolean | null;
  sharing_enabled?: boolean;
};

// where an app opens: its link on the lodge's public address, or its path when the page is at the lodge's own address
export const appLink = (a: { url: string; path?: string }) => a.url || a.path || "";

const isLoopbackHost = () =>
  typeof window !== "undefined" &&
  (/^(localhost|127\.0\.0\.1|\[::1\])$/.test(window.location.hostname) ||
    window.location.hostname.endsWith(".localhost"));

// On this computer any running app opens (.localhost). From elsewhere, a local-only app has no link.
export const canOpenApp = (a: LodgeApp) =>
  a.running && Boolean(appLink(a)) && (isLoopbackHost() || Boolean(a.tailnet || a.cloudflare || a.shared));

export const guestNames = (a: LodgeApp): string => {
  const shares = a.shares || [];
  if (shares.length > 0) return shares.join(", ");
  const count = a.guests ?? 0;
  return `${count} saved ${count === 1 ? "guest" : "guests"}`;
};

export const confirmParagraphs = (app: LodgeApp, what: ConfirmAction): { main: string; extra?: string } => {
  const shares = app.shares || [];
  const guests = shares.length || (app.guests ?? 0);
  const names = guestNames(app);
  if (what === "tailnet_on") {
    const at = app.port ? ` at :${app.port}` : "";
    const cmd = app.port ? `tailscale serve --https=${app.port}` : "tailscale serve";
    return {
      main: `Anyone on your Tailscale network can open ${app.name}${at} without signing in.`,
      extra: `Apps on the same Tailscale name share cookies, and host ${cmd} must forward ${app.port ? "to the lodge" : "its port to the lodge"}.`,
    };
  }
  if (what === "private_on") {
    return {
      main: `${app.name} becomes reachable at its Cloudflare address for whoever can open this Lodge.`,
      extra: guests > 0 ? `This also removes ${names} so only you can open it.` : undefined,
    };
  }
  if (what === "cloudflare_on") {
    const who = shares.length ? ` (${names})` : "";
    return {
      main: `${app.name} becomes reachable at its Cloudflare address for whoever can open this Lodge.`,
      extra:
        guests > 0 ? `${guests} saved guest${guests === 1 ? "" : "s"}${who} will regain access right away.` : undefined,
    };
  }
  if (what === "clear_shares") {
    return {
      main: `Remove ${names} so only you can open ${app.name}?`,
    };
  }
  const cf = Boolean(app.cloudflare || app.shared);
  const who = shares.length ? ` (${names})` : "";
  const guestNote =
    !cf && guests > 0
      ? `Turning Cloudflare back on also lets ${guests} saved guest${guests === 1 ? "" : "s"}${who} back in, even after public access ends.`
      : "";
  const domainNote = app.tunnel_domain
    ? `If your domain asks everyone to sign in at Cloudflare, visitors will still see that sign-in.`
    : "";
  return {
    main: `Anyone on the internet with the link will be able to open ${app.name} without signing in.`,
    extra: [guestNote, domainNote].filter(Boolean).join(" ") || undefined,
  };
};

const signInIssue = (status: AccessStatus | undefined, ready: boolean | undefined): AccessIssue | null => {
  const st = status || "unset";
  if (st === "invalid")
    return {
      label: "Sign-in damaged",
      cardTag: "Sign-in damaged",
      fix: "Your sign-in setting is damaged; on this computer, ask a wolt to repair it.",
    };
  if (st === "pending")
    return {
      label: "Confirm sign-in",
      cardTag: "Cloudflare · 1 step",
      fix: "Open your Lodge at its Cloudflare address and sign in within 10 minutes to confirm it's you.",
    };
  if (st === "expired")
    return {
      label: "1 step left",
      cardTag: "Cloudflare · 1 step",
      fix: "Sign-in wasn't confirmed in time — ask a wolt: finish my app sign-in setup.",
    };
  if (st === "unset" || !ready)
    return {
      label: "1 step left",
      cardTag: "Cloudflare · 1 step",
      fix: "To open apps from bookmarks or share them, ask a wolt: finish my app sign-in setup.",
    };
  return null;
};

// Per-app readiness check when Cloudflare is switched on: missing DNS address or unfinished sign-in setup.
export const appAccessIssue = (a: LodgeApp): AccessIssue | null => {
  if (!a.tunnel_domain || !(a.cloudflare || a.shared)) return null;
  if (a.access_status === "invalid") return signInIssue(a.access_status, a.access_ready);
  if (a.dns_ok === false)
    return {
      label: "No address yet",
      cardTag: "No address yet",
      fix: "This app has no Cloudflare web address yet — ask a wolt to set up app web addresses.",
    };
  return signInIssue(a.access_status, a.access_ready);
};

// Lodge-wide sign-in readiness issue for the Apps list header (one tappable tag, one plain sentence on tap).
export const lodgeAccessIssue = (list: LodgeApp[]): AccessIssue | null => {
  const named = list.find((a) => Boolean(a.tunnel_domain) && Boolean(a.cloudflare || a.shared));
  if (!named) return null;
  return signInIssue(named.access_status, named.access_ready);
};

// Read-only tags for an app card: Private / Shared · N / Public + Cloudflare (or readiness) + Tailscale, or Local only.
export const appCardTags = (a: LodgeApp): CardTag[] => {
  const cf = Boolean(a.cloudflare || a.shared);
  const ts = Boolean(a.tailnet);
  if (!cf && !ts) return [{ text: "Local only", tone: "local" }];
  const guests = a.shares?.length ?? a.guests ?? 0;
  const out: CardTag[] = [];
  if (cf) {
    if (a.shared) out.push({ text: "Public", tone: "public" });
    else if (guests > 0) out.push({ text: `Shared · ${guests}`, tone: "ok" });
    else out.push({ text: "Private", tone: "ok" });
    const issue = appAccessIssue(a);
    out.push(issue ? { text: issue.cardTag, tone: "warn" } : { text: "Cloudflare", tone: "ok" });
  }
  if (ts) out.push({ text: "Tailscale", tone: "ok" });
  return out;
};

// Short tag summary for compact text rows (Profile.tsx).
export const appReachLabel = (a: LodgeApp): string =>
  appCardTags(a)
    .map((t) => t.text)
    .join(" · ");
