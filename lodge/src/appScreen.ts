// The chat opened by an app's wolt button (/lodge-embed?app=NAME): whom the frame may listen to, and what is on
// screen in the app. The app only ever says what is on screen. Its address and its wolt come from the lodge.
import { useCallback, useEffect, useRef, useState } from "react";
import { type EmbedApp, embedApp, type Screen } from "./room";
import { sanitizeQuote } from "./sessionModel";

export const appOf = (search: string): string => {
  const names = new URLSearchParams(search).getAll("app");
  return names.length === 1 ? names[0] : names.length ? "?" : "";
};

const line = (raw: unknown, max: number) => sanitizeQuote(raw).split(/\s+/).join(" ").trim().slice(0, max);

/** What an app's page says is on screen, as plain capped text; null when it isn't that message. */
export function parseAppScreen(data: unknown, app: string): Screen | null {
  if (!data || typeof data !== "object") return null;
  const d = data as Record<string, unknown>;
  if (d.shellphone !== 1 || d.type !== "app-screen" || !d.screen || typeof d.screen !== "object") return null;
  const s = d.screen as Record<string, unknown>;
  const parts = {
    title: line(s.title, 120),
    path: line(s.path, 512),
    note: sanitizeQuote(s.note).trim().slice(0, 600),
    quote: sanitizeQuote(s.quote).trim(),
  };
  return { app, ...(Object.fromEntries(Object.entries(parts).filter(([, v]) => v)) as Omit<Screen, "app">) };
}

export function useAppScreen() {
  const [name] = useState(() => appOf(typeof location !== "undefined" ? location.search : ""));
  const [app, setApp] = useState<EmbedApp | null>(null);
  const [refused, setRefused] = useState(false);
  const [now, setNow] = useState<Screen | null>(null);
  const [dropped, setDropped] = useState(""); // the note the owner took off, until the screen changes
  const [spent, setSpent] = useState(""); // a selection already sent: it goes with one message, not with all
  const origin = useRef("");

  // Asked again before each message: an app that was shared meanwhile is cut off.
  const check = useCallback(async (): Promise<boolean> => {
    if (!name) return true;
    const got = await embedApp(name);
    if (got === undefined) return true; // no answer: the message itself will say it didn't go
    setApp(got);
    setRefused(!got);
    origin.current = got?.origin || "";
    return Boolean(got);
  }, [name]);

  useEffect(() => {
    if (!name) return;
    const up = () => window.parent.postMessage({ shellphone: 1, type: "embed-ready" }, origin.current);
    const hear = (e: MessageEvent) => {
      if (!origin.current || e.origin !== origin.current || e.source !== window.parent) return;
      if ((e.data as { type?: string } | null)?.type === "embed-ping") return up();
      const s = parseAppScreen(e.data, name);
      if (s) setNow(s);
    };
    window.addEventListener("message", hear);
    check().then((ok) => {
      if (ok && origin.current && window.parent !== window) up();
    });
    return () => window.removeEventListener("message", hear);
  }, [name, check]);

  const { quote, ...rest } = now || { app: name };
  const live: Screen | undefined = now ? { ...rest, ...(quote && quote !== spent ? { quote } : {}) } : undefined;
  const screen = live && JSON.stringify(live) !== dropped ? live : undefined;
  return {
    name,
    app,
    refused,
    screen,
    check,
    drop: () => setDropped(JSON.stringify(live)),
    sent: (s?: Screen) => s?.quote && setSpent(s.quote),
  };
}
