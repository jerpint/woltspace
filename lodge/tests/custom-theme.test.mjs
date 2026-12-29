// A made theme (src/customTheme.ts): both looks come from one choice, whatever it is, and both can be read.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "vite";
import { themeTokens } from "../scripts/theme-tokens.mjs";

const css = readFileSync(new URL("../src/index.css", import.meta.url), "utf8");
const { tokens } = themeTokens(css);
const light = Object.fromEntries(
  Object.entries(tokens)
    .filter(([, t]) => t.kind === "color")
    .map(([n, t]) => [n, t.default]),
);
const block = css.match(/:root\[data-look="dark"\] \{([\s\S]*?)\n\}/)[1].replace(/\/\*[\s\S]*?\*\//g, "");
const dark = {
  ...light,
  ...Object.fromEntries([...block.matchAll(/--(color-[\w-]+):\s*(#[0-9a-f]+);/g)].map((m) => [m[1], m[2]])),
};
const base = { light, dark };

const server = await createServer({
  server: { middlewareMode: true, hmr: false, ws: false },
  appType: "custom",
  logLevel: "silent",
});
const { build, plain } = await server.ssrLoadModule("/src/customTheme.ts");
test.after(() => server.close());

test("nothing chosen changes nothing", () => {
  assert.deepEqual(build(plain(), base).vars, { light: {}, dark: {} });
});

test("any point on the wheel, lighter or darker, reads in both looks", () => {
  const poor = [];
  for (const group of ["buttons", "background", "writing"])
    for (let deg = 0; deg < 360; deg += 15)
      for (const strength of [0, 0.5, 1])
        for (const shift of [-0.25, 0, 0.25]) {
          const custom = plain();
          custom.turns[group] = { deg, strength };
          custom.shift.light[group] = custom.shift.dark[group] = shift;
          const { faint } = build(custom, base);
          if (faint.light.length || faint.dark.length)
            poor.push(`${group} ${deg} ${strength} ${shift}: ${[...faint.light, ...faint.dark].join(", ")}`);
        }
  assert.deepEqual(poor.slice(0, 8), [], `${poor.length} choices read badly`);
});

test("a layer set by hand is exact where it was set, and the other look takes its hue", () => {
  const custom = plain();
  custom.hand["color-acc"] = { hex: "#1f6f8b", in: "light" };
  const { vars, faint } = build(custom, base);
  assert.equal(vars.light["color-acc"], "#1f6f8b");
  const [r, , b] = [1, 3, 5].map((i) => Number.parseInt(vars.dark["color-acc"].slice(i, i + 2), 16));
  assert.ok(b > r, `the dark button is blue too, not the lodge's orange: ${vars.dark["color-acc"]}`);
  assert.deepEqual(faint, { light: [], dark: [] });
});

test("writing set by hand so it can't be read is reported, not quietly changed", () => {
  const custom = plain();
  custom.hand["color-ink"] = { hex: base.light["color-paper"], in: "light" };
  const out = build(custom, base);
  assert.equal(out.vars.light["color-ink"], base.light["color-paper"]);
  assert.ok(out.faint.light.some((p) => p.startsWith("color-ink on")));
  assert.deepEqual(out.faint.dark, []);
});

test("buttons set by hand carry their hue to the other accent layers", () => {
  const { vars } = build({ ...plain(), hand: { "color-acc": { hex: "#ff3da8", in: "dark" } } }, base);
  for (const look of ["light", "dark"]) {
    assert.ok(vars[look]["color-acc-tab"]);
    assert.notEqual(vars[look]["color-acc-tab"], base[look]["color-acc-tab"]);
  }
});
