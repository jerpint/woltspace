// The fence: the counts in fence.json may go down, never up. See RULES.md for what to do instead of raising one.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { source, tools } from "../scripts/fence.mjs";

const kept = JSON.parse(readFileSync(new URL("../fence.json", import.meta.url), "utf8"));
const hold = (name, now, was) => {
  assert.ok(now <= was, `${name}: ${now}, and the fence is at ${was}. This change adds to it: see lodge/RULES.md.`);
  assert.equal(now, was, `${name} went down to ${now} (the fence says ${was}): record it with "npm run fence -- --write".`);
};

test("the source's counts do not go up", () => {
  const now = source();
  assert.deepEqual(Object.keys(now).sort(), Object.keys(kept).filter((k) => k !== "lint" && k !== "files not formatted").sort());
  for (const [name, n] of Object.entries(now)) hold(name, n, kept[name]);
});

test("no lint rule is broken more often, and no new rule is broken", () => {
  const now = tools();
  hold("files not formatted", now["files not formatted"], kept["files not formatted"]);
  for (const [rule, n] of Object.entries(now.lint)) hold(rule, n, kept.lint[rule] ?? 0);
  for (const rule of Object.keys(kept.lint)) if (!(rule in now.lint)) hold(rule, 0, kept.lint[rule]);
});
