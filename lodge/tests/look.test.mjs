// The dark look (index.css, :root[data-look="dark"]) reads as well as the light one: the same pairs, the same least contrast.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PAIRS, themeTokens } from "../scripts/theme-tokens.mjs";

const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
const { tokens } = themeTokens(css);
const block = css.match(/:root\[data-look="dark"\] \{([\s\S]*?)\n\}/)[1].replace(/\/\*[\s\S]*?\*\//g, "");
const dark = Object.fromEntries([...block.matchAll(/--(color-[\w-]+):\s*(#[0-9a-f]+);/g)].map((m) => [m[1], m[2]]));

const rgba = (h) => {
  const s = h.slice(1).length < 6 ? [...h.slice(1)].map((c) => c + c).join("") : h.slice(1);
  return [0, 2, 4, 6].map((i) => (s.length > i ? parseInt(s.slice(i, i + 2), 16) : 255));
};
const over = (top, under) => {
  const [t, u] = [rgba(top), rgba(under)];
  const mixed = [0, 1, 2].map((i) => Math.round((t[i] * t[3] + u[i] * (255 - t[3])) / 255));
  return `#${mixed.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
};
const light = (h) =>
  rgba(h)
    .slice(0, 3)
    .map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4))
    .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

test("the dark look only names tokens that exist", () => {
  assert.ok(Object.keys(dark).length > 40);
  assert.deepEqual(
    Object.keys(dark).filter((n) => !tokens[n]),
    [],
  );
});

test("text keeps its least contrast in the dark look", () => {
  const get = (n) => (n.startsWith("#") ? n : (dark[n] ?? tokens[n].default));
  const more = ["color-surface", "color-panel", "color-sidebar", "color-chrome"].flatMap((bg) => [
    { fg: "color-ink", bg, min: 4.5 },
    { fg: "color-ink-soft", bg, min: 4.5 },
    { fg: "color-dim", bg, min: 4.5 },
    { fg: "color-acc", bg, min: 3 },
  ]);
  const poor = [...PAIRS, ...more]
    .map((p) => ({ ...p, got: contrast(get(p.fg), p.over ? over(get(p.bg), get(p.over)) : get(p.bg)) }))
    .filter((p) => p.got < p.min)
    .map((p) => `${p.fg} on ${p.bg}: ${p.got.toFixed(2)}, needs ${p.min}`);
  assert.deepEqual(poor, []);
});
