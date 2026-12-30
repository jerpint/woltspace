// A lodge's own theme: three groups of colour (buttons, background, writing), each turned on the wheel and moved
// lighter or darker, and single layers set by hand. Both looks are built from it, over the lodge's own values, so
// sun and moon keep working. What is too faint to read is moved until it reads. Pure: the values come in.
import tokens from "../public/theme-tokens.json";
import { alphaOf, contrast, over, toHex, toLch, wheelHue } from "./colour";

export type Look = "light" | "dark";
export type Group = "buttons" | "background" | "writing";
export type Turn = { deg: number; strength: number }; // where on the wheel: the angle, and how far out (0 to 1)
export type Custom = {
  turns: Partial<Record<Group, Turn>>; // a group not turned keeps the lodge's own colours
  shift: Record<Look, Partial<Record<Group, number>>>; // lighter (+) or darker (-), one look at a time
  hand: Record<string, { hex: string; in: Look }>; // layers set by hand: exact in that look, its hue in the other
};
export type Values = Record<string, string>;
export const plain = (): Custom => ({ turns: {}, shift: { light: {}, dark: {} }, hand: {} });

// states, terminals and pictures keep their colours whatever the theme
const KEPT = /^color-(go|terminal|viewer.*|photo-badge|person-chip|working.*|online|waiting.*|resting|state-.*)$/;
export const groupOf = (name: string): Group | null =>
  KEPT.test(name)
    ? null
    : name.startsWith("color-acc")
      ? "buttons"
      : /^color-(ink.*|dim)$/.test(name)
        ? "writing"
        : "background";

// the layers a person can set one by one, each with the names it sets
export const LAYERS: { label: string; names: string[] }[] = [
  { label: "background", names: ["color-paper", "color-home"] },
  { label: "boxes and menus", names: ["color-panel", "color-surface"] },
  { label: "writing", names: ["color-ink", "color-ink-bubble"] },
  { label: "quiet writing", names: ["color-dim"] },
  { label: "buttons", names: ["color-acc"] },
  { label: "soft highlights", names: ["color-acc-soft", "color-acc-selected"] },
  { label: "side bars", names: ["color-chrome", "color-sidebar"] },
  { label: "lines and edges", names: ["color-line", "color-line-strong"] },
];

function turned(hex: string, group: Group, turn: Turn | undefined, shift: number): string {
  const from = toLch(hex);
  if ((!turn && !shift) || from.l > 0.995 || from.l < 0.02) return hex; // white and black stay
  const to = { ...from, l: Math.min(0.99, Math.max(0.03, from.l + shift)) };
  if (turn) {
    to.h = wheelHue(turn.deg);
    if (group === "buttons") to.c = from.c * (0.2 + turn.strength);
    else to.c = turn.strength * (group === "writing" ? 0.07 : 0.05);
  }
  return toHex(to, alphaOf(hex));
}

// lighter or darker, away from what it is read against, until it reads
function lift(hex: string, against: string, min: number): string {
  const up = toLch(against).l < 0.6;
  let at = toLch(hex);
  let out = hex;
  while (contrast(out, against) < min && (up ? at.l < 0.99 : at.l > 0.02)) {
    at = { ...at, l: at.l + (up ? 0.01 : -0.01) };
    out = toHex(at);
  }
  return out;
}

const reads = (look: Values) =>
  (tokens.pairs as { fg: string; bg: string; over?: string; min: number }[]).map((p) => {
    const get = (n: string) => (n.startsWith("#") ? n : look[n]);
    const under = p.over ? over(get(p.bg), get(p.over)) : get(p.bg);
    return { ...p, under, got: contrast(get(p.fg), under) };
  });

export function build(custom: Custom, base: Record<Look, Values>) {
  const out = { light: {} as Values, dark: {} as Values },
    faint = { light: [] as string[], dark: [] as string[] };
  for (const look of ["light", "dark"] as const) {
    // lighter or darker goes only as far as it still reads: ask for less until it does
    let made = paint(custom, base[look], look, 1);
    for (let part = 0.9; made.faint.length && part > -0.05; part -= 0.1)
      made = paint(custom, base[look], look, Math.max(0, part));
    faint[look] = made.faint;
    for (const [name, hex] of Object.entries(made.all)) if (hex !== base[look][name]) out[look][name] = hex;
  }
  return { vars: out, faint };
}

function paint(custom: Custom, base: Values, look: Look, part: number) {
  const all = { ...base };
  for (const [name, hex] of Object.entries(base)) {
    const group = groupOf(name);
    if (group) all[name] = turned(hex, group, custom.turns[group], (custom.shift[look][group] ?? 0) * part);
  }
  for (const [name, set] of Object.entries(custom.hand)) {
    if (!(name in base)) continue;
    const { c, h } = toLch(set.hex);
    all[name] = set.in === look ? set.hex : toHex({ l: toLch(base[name]).l, c, h }, alphaOf(base[name]));
  }
  // buttons set by hand: the other accent layers (chosen rows, your own reaction) take its hue, keeping their lightness
  const acc = custom.hand["color-acc"];
  if (acc) {
    const { c, h } = toLch(acc.hex);
    const from = toLch(base["color-acc"]).c || 1;
    for (const [name, hex] of Object.entries(base)) {
      if (!name.startsWith("color-acc-") || custom.hand[name]) continue;
      const to = toLch(hex);
      all[name] = toHex({ l: to.l, c: (to.c * c) / from, h }, alphaOf(hex));
    }
  }
  // move what the page made, never what the person set
  for (const p of reads(all)) {
    if (p.got >= p.min) continue;
    const fixed = p.fg.startsWith("#") ? p.bg : p.fg;
    if (custom.hand[fixed]?.in === look) continue;
    all[fixed] = lift(all[fixed], p.fg.startsWith("#") ? p.fg : p.under, p.min);
  }
  const faint = reads(all)
    .filter((p) => p.got < p.min && !(p.got >= contrastIn(base, p)))
    .map((p) => `${p.fg} on ${p.bg}`);
  return { all, faint };
}
// the lodge's own reading of a pair: a theme is not held to more than the lodge itself manages
function contrastIn(base: Values, p: { fg: string; bg: string; over?: string }) {
  const get = (n: string) => (n.startsWith("#") ? n : base[n]);
  return contrast(get(p.fg), p.over ? over(get(p.bg), get(p.over)) : get(p.bg));
}
