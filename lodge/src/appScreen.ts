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
  const [off, setOff] = useState({ screen: "", quote: "" }); // the screen whose note the owner took off
  const [spent, setSpent] = useState(""); // a selection already sent: it goes with one message, not with all
  const [big, setBig] = useState(false);
  const [hidden, setHidden] = useState(0); // how often the drawer was closed: nothing records behind a closed drawer
  const [open, setOpen] = useState(true); // the drawer is on screen: a closed one keeps its frame, and reads nothing
  const origin = useRef("");
  const closeTo = useRef(""); // the app's address as last confirmed: an app cut off since can still be told to close

  // Asked again before each message: an app that was shared meanwhile is cut off.
  // The answer is the app as the lodge knows it now: its wolt may have changed since the chat opened.
  const check = useCallback(async (): Promise<EmbedApp | null> => {
    if (!name) return null;
    const got = await embedApp(name);
    if (got === undefined) return null; // no answer is not a yes
    setApp(got);
    setRefused(!got);
    origin.current = got?.origin || "";
    if (got) closeTo.current = got.origin;
    return got;
  }, [name]);

  useEffect(() => {
    if (!name) return;
    const up = () => window.parent.postMessage({ shellphone: 1, type: "embed-ready" }, origin.current);
    const hear = (e: MessageEvent) => {
      if (!origin.current || e.origin !== origin.current || e.source !== window.parent) return;
      const d = e.data as { type?: string; big?: unknown } | null;
      if (d?.type === "embed-ping") return up();
      if (d?.type === "embed-size") return setBig(d.big === true);
      if (d?.type === "embed-hidden") {
        setOpen(false);
        return setHidden((n) => n + 1);
      }
      if (d?.type === "embed-shown") return setOpen(true);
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
  const picked = quote && quote !== spent ? { quote } : {};
  const at = JSON.stringify([rest.path, rest.title]);
  let screen: Screen | undefined = now ? { ...rest, ...picked } : undefined;
  // Taken off, it stays off on that screen, however the note changes. Text selected since then is the owner's own
  // doing: it comes back alone.
  if (screen && off.screen === at)
    screen = picked.quote && quote !== off.quote ? { ...screen, note: undefined } : undefined;
  return {
    name,
    app,
    refused,
    screen,
    check,
    big,
    hidden,
    open,
    // the drawer around the chat is the app's: closing and resizing it are the only things ever asked of it
    ask: (type: "embed-close" | "embed-expand", more = {}) => {
      const to = origin.current || (type === "embed-close" ? closeTo.current : "");
      if (to) window.parent.postMessage({ shellphone: 1, type, ...more }, to);
    },
    closable: () => Boolean(origin.current || closeTo.current),
    drop: () => setOff({ screen: at, quote: quote || "" }),
    sent: (s?: Screen) => s?.quote && setSpent(s.quote),
  };
}

/** A session is told once what is on screen, and again when that changed: it still has the last note. */
export function useToldOnce(now: Screen | undefined, goesTo: string, sessionOf: (chat: string) => string) {
  const [told, setTold] = useState({ chat: "", note: "" });
  const noteOf = (s: Screen) => JSON.stringify([s.path, s.title, s.note]);
  const known =
    now && !now.quote && told.chat && told.note === noteOf(now) && goesTo && sessionOf(told.chat) === goesTo;
  return { screen: known ? undefined : now, tell: (chat: string, s: Screen) => setTold({ chat, note: noteOf(s) }) };
}
