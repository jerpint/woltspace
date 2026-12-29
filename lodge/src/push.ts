// Notifications: the home-screen app registers a service worker; "notify me" asks once, then the room pushes new
// messages to this phone whenever the room isn't on screen.
import { relayRoom } from "./relay";
import { useEffect, useState } from "react";

const b64key = (k: string) =>
  Uint8Array.from(atob(k.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat(-k.length & 3)), (c) => c.charCodeAt(0));

// "none": the phone could, but this shell can't send notifications (no key); "off": not on this phone, or turned down
async function setup(ask: boolean): Promise<"ask" | "on" | "off" | "none"> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !window.Notification) return "off";
  const asked = await fetch("/api/push");
  if (!asked.ok) throw new Error("no answer about notifications"); // a lodge that is restarting: not a "no", ask again
  const { key } = (await asked.json()) as { key?: string };
  if (!key) return "none"; // this room can't send notifications
  const reg = await navigator.serviceWorker.register("/sw.js");
  if (Notification.permission === "default" && !ask) return "ask";
  if (Notification.permission === "default" && (await Notification.requestPermission()) !== "granted") return "off";
  if (Notification.permission !== "granted") return "off";
  await navigator.serviceWorker.ready;
  const sub =
    (await reg.pushManager.getSubscription()) ||
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64key(key) }));
  await fetch("/api/push", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ subscription: sub.toJSON() }),
  });
  return "on";
}

export const RETRY_AFTER = [3000, 10000, 30000, 60000]; // ms between asks while the lodge gives no answer

// "ask" while this phone could turn notifications on; turnOn() is what the bell does.
export function usePush(report: (e: string) => void) {
  const [state, setState] = useState<"ask" | "on" | "off" | "none">("off");
  useEffect(() => {
    if (relayRoom) return; // through the relay: no notifications yet, and nothing outside the sealed pipe
    // No answer (the lodge is restarting, the phone is offline) says nothing about notifications: ask again, a
    // little later each time, and then when the app is looked at again.
    let gone = false,
      tries = 0,
      timer: ReturnType<typeof setTimeout> | undefined;
    const ask = () => {
      clearTimeout(timer);
      setup(false).then(
        (s) => {
          if (!gone) setState(s);
          tries = -1; // answered: done
        },
        () => {
          if (!gone && tries >= 0 && tries < RETRY_AFTER.length) timer = setTimeout(ask, RETRY_AFTER[tries++]);
        },
      );
    };
    const seen = () => {
      if (document.visibilityState === "visible" && tries >= RETRY_AFTER.length) {
        tries = 0;
        ask();
      }
    };
    ask();
    document.addEventListener("visibilitychange", seen);
    return () => {
      gone = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", seen);
    };
  }, []);
  // an iPhone shows the permission prompt only when it's asked straight from the tap, before anything is awaited
  const turnOn = () =>
    (window.Notification?.permission === "default" ? Notification.requestPermission() : Promise.resolve())
      .then(() => setup(true))
      .then((s) => {
        setState(s);
        if (s === "on") report("Notifications on for this phone.");
      })
      .catch((e) => report("Couldn't turn on notifications: " + e.message));
  return { state, ask: state === "ask", turnOn };
}
