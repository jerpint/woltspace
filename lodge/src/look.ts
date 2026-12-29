// Light or dark, for the whole page: `data-look` on <html>, which index.css reads. Until someone picks, the page
// follows the device; a pick stays on this device until it agrees with the device again (like the sky, Sky.tsx).
// index.html sets the same attribute before the first paint, so a dark page never flashes light: keep the two alike.
import { useSyncExternalStore } from "react";

export type Look = "light" | "dark";
const KEY = "look",
  CHANGED = "look";
const device = (): Look =>
  typeof matchMedia !== "undefined" && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
// this visit's pick, for a browser that keeps nothing (private mode)
let here: Look | null = null;
const picked = (): Look | null => {
  try {
    const v = localStorage.getItem(KEY);
    if (v === "light" || v === "dark") return v;
  } catch {
    /* nothing kept here */
  }
  return here;
};
// the chat drawer sits inside the lodge's other pages, which are light
const embedded = () => typeof location !== "undefined" && location.pathname.startsWith("/lodge-embed");
export const look = (): Look => (embedded() ? "light" : picked() || device());

// An iPhone colours the strip behind its clock from what is fixed at the top of the page, and looks again only when
// something new is fixed there: a changed colour alone leaves the old one up. So a thin bar in the page's colour goes
// there for a moment.
function repaintBar() {
  const bar = document.createElement("div");
  bar.setAttribute("aria-hidden", "true");
  bar.className = "look-bar";
  document.body?.append(bar);
  setTimeout(() => bar.remove(), 400);
}

function wearLook() {
  const root = document.documentElement,
    turned = !!root.dataset.look && root.dataset.look !== look();
  root.dataset.look = look();
  if (turned) {
    repaintBar();
    window.dispatchEvent(new Event("sky")); // the sky goes with the look, whoever turned it: a tap, the device, another tab
  }
  if (typeof getComputedStyle === "undefined") return; // a test page without styles
  const paper = getComputedStyle(root).getPropertyValue("--color-paper").trim();
  if (paper) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", paper); // the phone's status bar
}

export function setLook(to: Look) {
  here = to === device() ? null : to;
  try {
    localStorage.removeItem("sky"); // the sky goes with the look; its own sun and moon can still change it after
    if (here)
      localStorage.setItem(KEY, here); // last: it is what tells the other tabs
    else localStorage.removeItem(KEY);
  } catch {
    /* private mode: until reload */
  }
  wearLook();
  window.dispatchEvent(new Event(CHANGED));
}

function watch(changed: () => void) {
  const device = typeof matchMedia !== "undefined" ? matchMedia("(prefers-color-scheme: dark)") : null;
  const sync = () => {
    wearLook();
    changed();
  };
  const elsewhere = (e: StorageEvent) => {
    if (!e.key || e.key === KEY) sync(); // no key: everything was cleared
  };
  window.addEventListener(CHANGED, sync);
  window.addEventListener("storage", elsewhere); // another tab picked
  device?.addEventListener?.("change", sync);
  return () => {
    window.removeEventListener(CHANGED, sync);
    window.removeEventListener("storage", elsewhere);
    device?.removeEventListener?.("change", sync);
  };
}
export const useLook = () => useSyncExternalStore(watch, look, () => "light" as Look);

if (typeof document !== "undefined") wearLook();
