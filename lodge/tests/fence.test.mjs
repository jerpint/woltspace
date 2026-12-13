// The fence: the counts in fence.json may go down, never up. See RULES.md for what to do instead of raising one.
// A count that went down passes, with a note: several changes can land side by side without each rewriting
// fence.json. Whoever lowers one may record it (`npm run fence -- --write`); the fence is tightened that way.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { source, tools } from "../scripts/fence.mjs";

const kept = JSON.parse(readFileSync(new URL("../fence.json", import.meta.url), "utf8"));
const hold = (t, name, now, was, hint = "") => {
  assert.ok(
    now <= was,
    `${name}: ${now}, and the fence is at ${was}. This change adds to it: see lodge/RULES.md.${hint}`,
  );
  if (now < was)
    t.diagnostic(`${name} is down to ${now} (the fence says ${was}): record it with "npm run fence -- --write"`);
};

test("the source's counts do not go up", (t) => {
  const now = source();
  assert.deepEqual(
    Object.keys(now).sort(),
    Object.keys(kept)
      .filter((k) => k !== "lint" && k !== "files not formatted")
      .sort(),
  );
  for (const [name, n] of Object.entries(now))
    hold(t, name, n, kept[name], ` Where they are: npm run fence -- --where "${name}"`);
});

test("no lint rule is broken more often, and no new rule is broken", (t) => {
  const now = tools();
  hold(
    t,
    "files not formatted",
    now["files not formatted"],
    kept["files not formatted"],
    " Run: npm run format",
  );
  for (const [rule, n] of Object.entries(now.lint)) hold(t, rule, n, kept.lint[rule] ?? 0, " See it: npm run lint");
});
