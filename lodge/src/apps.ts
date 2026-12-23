// The lodge's apps as the page knows them: what /api/apps says of one, and when it can be opened from here.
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
  guests?: number;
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
