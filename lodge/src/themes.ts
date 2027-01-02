// Which preset theme the page wears: `data-theme` on <html>, which themes.css reads. It is apart from light and dark
// (look.ts): every theme has both. A pick stays on this device; "the lodge" is no attribute at all, the page as it is.
// index.html sets the same attribute before the first paint: keep the two alike.
import { useSyncExternalStore } from "react";
import tokens from "../public/theme-tokens.json";
import { build, type Custom, type Look, plain, type Values } from "./customTheme";

export const THEMES = [
  { id: "lodge", name: "the lodge" },
  { id: "misty-pond", name: "misty pond" },
  { id: "autumn-bank", name: "autumn bank" },
  { id: "berry-dusk", name: "berry dusk" },
] as const;
export type Theme = (typeof THEMES)[number]["id"] | "custom"; // custom: the one made here
const KEY = "theme";
const known = (v: unknown): v is Theme => v === "custom" || THEMES.some((t) => t.id === v);
const MADE = "theme-custom"; // the made theme: what was chosen, and the colours it came to
// this visit's pick, for a browser that keeps nothing (private mode)
let here: Theme = "lodge";
export const theme = (): Theme => {
  try {
    const v = localStorage.getItem(KEY);
    return known(v) ? v : "lodge";
  } catch {
    return here;
  }
};
// the chat drawer sits inside the lodge's other pages, which wear no theme
const embedded = () => typeof location !== "undefined" && location.pathname.startsWith("/lodge-embed");

// The lodge's own values in both looks, read off the page with no theme on: nothing is painted in between.
export function lodgeValues(): Record<Look, Values> {
  const root = document.documentElement,
    { theme: worn, look } = root.dataset,
    out = { light: {} as Values, dark: {} as Values };
  delete root.dataset.theme;
  for (const l of ["light", "dark"] as const) {
    root.dataset.look = l;
    const style = getComputedStyle(root);
    for (const [name, t] of Object.entries(tokens.tokens)) {
      if (t.kind !== "color") continue;
      const v = style.getPropertyValue(`--${name}`).trim();
      out[l][name] = /^#[0-9a-f]{3,8}$/i.test(v) ? v : String(t.default);
    }
  }
  if (worn) root.dataset.theme = worn;
  if (look) root.dataset.look = look;
  else delete root.dataset.look;
  return out;
}

export function made(): { custom: Custom; vars: Record<Look, Values> } {
  try {
    const v = JSON.parse(localStorage.getItem(MADE) || "");
    if (v?.custom?.turns && v.vars?.light && v.vars.dark) return v;
  } catch {
    /* nothing kept, or not ours */
  }
  return { custom: plain(), vars: { light: {}, dark: {} } };
}
// the made theme's colours as a style of its own, so sun and moon switch it like any other
function wearVars(vars: Record<Look, Values>) {
  let style = document.getElementById("custom-theme");
  if (!style) {
    style = document.createElement("style");
    style.id = "custom-theme";
    document.head.append(style);
  }
  const lines = (v: Values) =>
    Object.entries(v)
      .filter(([n, c]) => /^color-[a-z-]+$/.test(n) && /^#[0-9a-f]{3,8}$/i.test(c))
      .map(([n, c]) => `--${n}:${c}`)
      .join(";");
  style.textContent = `:root[data-theme="custom"]{${lines(vars.light)}}:root[data-theme="custom"][data-look="dark"]{${lines(vars.dark)}}`;
}
export function tryCustom(custom: Custom, base: Record<Look, Values>) {
  const out = build(custom, base);
  wearVars(out.vars);
  tryTheme("custom", false);
  return out;
}
export function keepCustom(custom: Custom, base: Record<Look, Values>) {
  try {
    localStorage.setItem(MADE, JSON.stringify({ custom, vars: build(custom, base).vars }));
  } catch {
    /* private mode: until reload */
  }
  setTheme("custom");
}

// put a theme on without keeping it: the window shows what you would get
export function tryTheme(id: Theme, kept = true) {
  const root = document.documentElement;
  if (id === "custom" && kept) wearVars(made().vars);
  if (id === "lodge" || embedded()) delete root.dataset.theme;
  else root.dataset.theme = id;
  window.dispatchEvent(new Event("look")); // look.ts recolours the phone's status bar
}

export function setTheme(id: Theme) {
  here = id;
  try {
    if (id === "lodge") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, id);
  } catch {
    /* private mode: until reload */
  }
  tryTheme(id);
  window.dispatchEvent(new Event(KEY));
}

function watch(changed: () => void) {
  const elsewhere = (e: StorageEvent) => {
    if (e.key && e.key !== KEY) return;
    tryTheme(theme()); // another tab picked
    changed();
  };
  window.addEventListener(KEY, changed);
  window.addEventListener("storage", elsewhere);
  return () => {
    window.removeEventListener(KEY, changed);
    window.removeEventListener("storage", elsewhere);
  };
}
export const useTheme = () => useSyncExternalStore(watch, theme, () => "lodge" as Theme);

if (typeof document !== "undefined" && theme() !== "lodge") tryTheme(theme());
