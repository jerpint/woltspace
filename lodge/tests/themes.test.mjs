// The preset themes (src/themes.css) read as well as the lodge itself: the same pairs, the same least contrast, light and dark.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PAIRS, themeTokens } from "../scripts/theme-tokens.mjs";

const read = (p) => readFileSync(new URL(p, import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const index = read("../src/index.css"),
  themes = read("../src/themes.css"),
  { tokens } = themeTokens(index);
const values = (body) =>
  Object.fromEntries([...body.matchAll(/--(color-[\w-]+):\s*(#[0-9a-f]+);/g)].map((m) => [m[1], m[2]]));
const dark = values(index.match(/:root\[data-look="dark"\] \{([\s\S]*?)\n\}/)[1]);
const block = (sel) => values(themes.match(new RegExp(`(?:^|\\n)${sel} \\{([\\s\\S]*?)\\n\\}`))[1]);
const ids = [...read("../src/themes.ts").matchAll(/id: "([a-z-]+)"/g)].map((m) => m[1]).filter((i) => i !== "lodge");

const rgba = (h) => {
  const s = h.slice(1).length < 6 ? [...h.slice(1)].map((c) => c + c).join("") : h.slice(1);
  return [0, 2, 4, 6].map((i) => (s.length > i ? parseInt(s.slice(i, i + 2), 16) : 255));
};
const over = (top, under) => {
  const [t, u] = [rgba(top), rgba(under)];
  const mixed = [0, 1, 2].map((i) => Math.round((t[i] * t[3] + u[i] * (255 - t[3])) / 255));
  return `#${mixed.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
};
const lum = (h) =>
  rgba(h)
    .slice(0, 3)
    .map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4))
    .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

test("every theme in the list has a light and a dark block that name the same real tokens", () => {
  assert.ok(ids.length >= 3);
  for (const id of ids) {
    const light = block(`:root\\[data-theme="${id}"\\]`),
      night = block(`:root\\[data-theme="${id}"\\]\\[data-look="dark"\\]`);
    assert.deepEqual(
      Object.keys(night),
      Object.keys(light),
      `${id}: a name set in one look only would leak into the other`,
    );
    assert.deepEqual(
      Object.keys(light).filter((n) => !tokens[n]),
      [],
      id,
    );
  }
});

test("text keeps its least contrast in every theme, light and dark", () => {
  const poor = [];
  for (const id of ids)
    for (const look of ["light", "dark"]) {
      const night = look === "dark";
      const set = block(`:root\\[data-theme="${id}"\\]${night ? '\\[data-look="dark"\\]' : ""}`);
      const get = (n) => (n.startsWith("#") ? n : (set[n] ?? (night ? dark[n] : undefined) ?? tokens[n].default));
      for (const p of PAIRS) {
        const got = contrast(get(p.fg), p.over ? over(get(p.bg), get(p.over)) : get(p.bg));
        if (got < p.min) poor.push(`${id} ${look}: ${p.fg} on ${p.bg}: ${got.toFixed(2)}, needs ${p.min}`);
      }
    }
  assert.deepEqual(poor, []);
});
