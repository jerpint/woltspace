// Builds public/theme-tokens.json from the @theme block of src/index.css: the tokens a theme file may override, their
// kind, bounds and default. The Lodge connector and the page both read this one list. Run: node scripts/theme-tokens.mjs
import { readFileSync, writeFileSync } from "node:fs";

// What a theme may change (v1). Layers, shadows and fonts are not themeable.
export const KINDS = {
  color: { grammar: "hex", note: "#rgb, #rgba, #rrggbb or #rrggbbaa" },
  text: { unit: "px", min: 9, max: 24, note: "font size in px, at most one decimal" },
  radius: { unit: "px", min: 0, max: 32, note: "corner radius in px, at most one decimal" },
};

// Colours that draw text, icons or status dots, or that such things sit on: a theme may not make them see-through
// (tests/theme.test.mjs checks every text/icon use in src/ is listed). Washes, lines, scrims and glass may stay see-through.
export const OPAQUE = [
  "color-paper",
  "color-panel",
  "color-surface",
  "color-chrome",
  "color-chrome-raised",
  "color-pane-head",
  "color-home",
  "color-sidebar",
  "color-rail",
  "color-rail-on",
  "color-rail-hover",
  "color-acc",
  "color-go",
  "color-ink",
  "color-dim",
  "color-ink-soft",
  "color-ink-mid",
  "color-ink-bubble",
  "color-ink-tinted-code",
  "color-rail-ink",
  "color-working",
  "color-working-ink",
  "color-waiting",
  "color-waiting-ink",
  "color-waiting-label",
  "color-online",
  "color-resting",
  "color-state-waiting",
  "color-state-resting",
  "color-state-off",
];

// Text on its background, with the least contrast a theme must keep (WCAG ratio). `over`: the background is see-through
// and is checked as drawn over that colour. "#ffffff" is the send button's icon. waiting-label is 2.86 on panel by default,
// so its floor is 2.5 until that default changes.
export const PAIRS = [
  ...[
    "color-paper",
    "color-panel",
    "color-chrome",
    "color-chrome-raised",
    "color-pane-head",
    "color-home",
    "color-sidebar",
  ].map((bg) => ({ fg: "color-ink", bg, min: 4.5 })),
  { fg: "color-ink-mid", bg: "color-paper", min: 4.5 },
  { fg: "color-ink-mid", bg: "color-panel", min: 4.5 },
  { fg: "color-ink-bubble", bg: "color-bubble-glass", over: "color-paper", min: 4.5 },
  { fg: "color-rail-ink", bg: "color-rail", min: 4.5 },
  { fg: "color-rail-ink", bg: "color-rail-on", min: 4.5 },
  { fg: "color-rail-ink", bg: "color-rail-hover", min: 4.5 },
  { fg: "color-dim", bg: "color-paper", min: 3 },
  { fg: "color-dim", bg: "color-panel", min: 3 },
  { fg: "color-dim", bg: "color-sidebar", min: 3 },
  { fg: "color-ink-soft", bg: "color-paper", min: 3 },
  { fg: "color-ink-soft", bg: "color-panel", min: 3 },
  { fg: "color-ink-soft", bg: "color-chrome", min: 3 },
  { fg: "color-acc", bg: "color-paper", min: 3 },
  { fg: "color-acc", bg: "color-panel", min: 3 },
  { fg: "#ffffff", bg: "color-acc", min: 3 },
  { fg: "color-go", bg: "color-paper", min: 3 },
  { fg: "color-working", bg: "color-paper", min: 3 },
  { fg: "color-working-ink", bg: "color-panel", min: 3 },
  { fg: "color-waiting-ink", bg: "color-paper", min: 3 },
  { fg: "color-waiting-ink", bg: "color-panel", min: 3 },
  { fg: "color-waiting-label", bg: "color-panel", min: 2.5 },
];

export function themeTokens(css) {
  const theme = css.match(/@theme\s*\{([\s\S]*?)\n\}/)[1].replace(/\/\*[\s\S]*?\*\//g, "");
  const tokens = {};
  for (const [, kind, name, value] of theme.matchAll(/--(color|text|radius)-([\w-]+)\s*:\s*([^;]+);/g))
    tokens[`${kind}-${name}`] = { kind, default: value.trim() };
  for (const name of OPAQUE) if (tokens[name]) tokens[name].opaque = true;
  return { version: 1, kinds: KINDS, tokens, pairs: PAIRS };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const root = new URL("..", import.meta.url);
  const out = themeTokens(readFileSync(new URL("src/index.css", root), "utf8"));
  writeFileSync(new URL("public/theme-tokens.json", root), JSON.stringify(out, null, 1) + "\n");
  console.log(Object.keys(out.tokens).length, "themeable tokens");
}
