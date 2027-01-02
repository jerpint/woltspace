import assert from "node:assert/strict";
import { after, test } from "node:test";
import { createServer } from "vite";

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "silent" });
after(() => vite.close());
const { ask, fromColours, DESCRIPTION_MAX } = await vite.ssrLoadModule("/src/describe.ts");

test("the words go to the wolt on one line, cut to size, with the names it may use", () => {
  const out = ask(`dusk\nover   water ${"x".repeat(400)}`);
  const [first] = out.split("\n");
  assert.match(first, /"dusk over water x+"/);
  assert.ok(first.length < DESCRIPTION_MAX + 60);
  assert.match(out, /wolt\/lodge-theme\.txt/);
  assert.match(out, /color-paper, color-home/);
});

test("checked colours become a theme set in the light look; other names are left alone", () => {
  const made = fromColours({ "--color-acc": "#1f6f8b", "--color-go": "#ffffff" });
  assert.deepEqual(made.hand, { "color-acc": { hex: "#1f6f8b", in: "light" } });
});

test("a dark page colour makes them the dark look's colours", () => {
  const made = fromColours({ "--color-paper": "#0d0221", "--color-acc": "#ff2a6d" });
  assert.deepEqual(made.hand["color-acc"], { hex: "#ff2a6d", in: "dark" });
});

test("the wolt is given every name a dark set needs to pass the reading check, and they are kept", () => {
  assert.match(ask("night"), /color-ink-soft, color-working-ink/);
  assert.ok(fromColours({ "--color-ink-mid": "#ddddff" }).hand["color-ink-mid"]);
});
