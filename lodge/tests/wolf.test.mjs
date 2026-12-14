// Wolves (src/wolf.ts): the schedule <-> pills shapes, the sentence in words, lodge-time formatting, and the
// calls to the connector.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const {
  toPills,
  fromPills,
  scheduleWords,
  localEpoch,
  friendlyWhen,
  wolfProblem,
  addWolf,
  editWolf,
  removeWolf,
  fireWolf,
  fetchWolves,
  fetchWolfFires,
} = await vite.ssrLoadModule("/src/wolf.ts");
await vite.close();

test("a recurring schedule reads back into pills, and pills write the same schedule back", () => {
  assert.deepEqual(toPills({ schedule: "0 8 * * *" }).repeat, "daily");
  assert.equal(toPills({ schedule: "0 8 * * *" }).time, "08:00");
  assert.equal(toPills({ schedule: "30 17 * * 1-5" }).repeat, "weekdays");
  assert.deepEqual(toPills({ schedule: "0 9 * * 1,3,5" }).days, [1, 3, 5]);
  assert.equal(toPills({ schedule: "0 9 * * 1,3,5" }).repeat, "days");
  assert.equal(toPills({ schedule: "0 9 15 * *" }).repeat, "monthly");
  assert.equal(toPills({ schedule: "0 9 15 * *" }).dom, 15);
  assert.equal(toPills({ schedule: "*/5 * * * *" }).repeat, "custom"); // not one of the pill shapes
  for (const schedule of ["0 8 * * *", "30 17 * * 1-5", "0 9 * * 1,3,5", "0 9 15 * *"]) {
    assert.deepEqual(fromPills(toPills({ schedule })), { schedule });
  }
});

test("a one-off reads back into pills with its date and time, and writes the same `at` back", () => {
  const p = toPills({ at: "2026-03-22T14:30" });
  assert.deepEqual(p.repeat, "once");
  assert.equal(p.date, "2026-03-22");
  assert.equal(p.time, "14:30");
  assert.deepEqual(fromPills(p), { at: "2026-03-22T14:30" });
});

test("a custom schedule keeps its cron text and writes it back unchanged", () => {
  const p = toPills({ schedule: "*/15 9-17 * * 1-5" });
  assert.equal(p.repeat, "custom");
  assert.deepEqual(fromPills(p), { schedule: "*/15 9-17 * * 1-5" });
});

test("the sentence in words, in classic's voice", () => {
  assert.equal(scheduleWords({ schedule: "0 8 * * *" }), "Every day at 8:00am");
  assert.equal(scheduleWords({ schedule: "30 17 * * 1-5" }), "Every weekday at 5:30pm");
  assert.equal(scheduleWords({ schedule: "0 9 * * 1,5" }), "Every week on Mon, Fri at 9:00am");
  assert.equal(scheduleWords({ schedule: "0 9 3 * *" }), "Every month on the 3rd at 9:00am");
  assert.equal(scheduleWords({ at: "2026-03-22T14:30" }), "Once, on 2026-03-22 at 2:30pm");
  assert.match(scheduleWords({ schedule: "*/5 * * * *" }), /custom schedule/);
});

test("a one-off's date in words, in the lodge's own zone", () => {
  assert.equal(scheduleWords({ at: "2026-03-22T14:30" }, "America/Toronto"), "Once, on Sun, Mar 22 at 2:30pm");
  // near midnight, 14 hours from UTC: a naive parse (treating the wall time as UTC, or the test runner's own
  // zone) would roll this over to Jan 2; read as the lodge's own wall clock, it stays on Jan 1
  assert.equal(scheduleWords({ at: "2026-01-01T23:45" }, "Pacific/Kiritimati"), "Once, on Thu, Jan 1 at 11:45pm");
});

test("a lodge-local naive stamp names the same wall clock in the lodge's zone, whatever the viewer's own zone is", () => {
  const t = localEpoch("2026-06-15T09:30:00", "America/New_York");
  const seen = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hourCycle: "h23",
    hour: "numeric",
    minute: "numeric",
  }).formatToParts(new Date(t));
  const o = Object.fromEntries(seen.map((p) => [p.type, p.value]));
  assert.equal(`${+o.hour}:${o.minute}`, "9:30");
});

test("friendlyWhen says today, tomorrow, or the day, in the lodge's own zone", () => {
  const tz = "America/New_York";
  const now = Date.now();
  assert.match(friendlyWhen(now, tz), /^today at /);
  assert.match(friendlyWhen(now + 86400e3, tz), /^tomorrow at /);
  assert.match(friendlyWhen(now + 10 * 86400e3, tz), /^[A-Z][a-z]{2}, [A-Z][a-z]{2} \d+ at /);
  assert.equal(friendlyWhen("not a date", tz), "");
});

test("what the page itself refuses, before asking the lodge", () => {
  const p = toPills({ schedule: "0 8 * * *" });
  assert.equal(wolfProblem("", "x", p), "Choose which wolt to wake up.");
  assert.equal(wolfProblem("softie", "  ", p), "Tell the wolt what to do when it wakes up.");
  assert.equal(wolfProblem("softie", "x", { ...p, repeat: "days", days: [] }), "Keep at least one day.");
  assert.equal(wolfProblem("softie", "x", p), "");
  assert.equal(wolfProblem("softie", "x", { ...toPills({ at: "2026-03-22T14:30" }), date: "bad" }), "Pick a date.");
});

function fakeFetch(answer) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({
      url: String(url),
      method: init?.method || "GET",
      body: init?.body ? JSON.parse(init.body) : undefined,
    });
    return answer(calls.at(-1));
  };
  return calls;
}
const ok = (body) => ({ ok: true, json: async () => body });
const refused = (body, status = 400) => ({ ok: false, status, json: async () => body });

test("adding a wolf posts exactly what the form built, and the lodge's cron comes back", async () => {
  const calls = fakeFetch(() => ok({ cron: { wolt: "softie", name: "digest", prompt: "x" } }));
  const r = await addWolf("softie", { schedule: "0 8 * * *", prompt: "x" });
  assert.equal(calls[0].url, "/api/wolves/add");
  assert.deepEqual(calls[0].body, { wolt: "softie", schedule: "0 8 * * *", prompt: "x" });
  assert.deepEqual(r, { ok: true, cron: { wolt: "softie", name: "digest", prompt: "x" } });
});

test("undo restores a removed wolf by name", async () => {
  const calls = fakeFetch(() => ok({ cron: { wolt: "softie", name: "digest" } }));
  await addWolf("softie", { schedule: "0 8 * * *", prompt: "x" }, "digest");
  assert.equal(calls[0].body.name, "digest");
});

test("editing can move a wolf to another wolt", async () => {
  const calls = fakeFetch(() => ok({ cron: { wolt: "commie", name: "digest" } }));
  const r = await editWolf("softie", "digest", { prompt: "y" }, "commie");
  assert.deepEqual(calls[0].body, { wolt: "softie", name: "digest", prompt: "y", move_to: "commie" });
  assert.equal(r.cron.wolt, "commie");
});

test("removing and running now post only the wolt and the name", async () => {
  let calls = fakeFetch(() => ok({ ok: true }));
  assert.deepEqual(await removeWolf("softie", "digest"), { ok: true });
  assert.deepEqual(calls[0].body, { wolt: "softie", name: "digest" });
  calls = fakeFetch(() => ok({ session: "softie-digest-1", url: "https://example.test/tui?session=1" }));
  const fired = await fireWolf("softie", "digest");
  assert.deepEqual(fired, { ok: true, session: "softie-digest-1", url: "https://example.test/tui?session=1" });
});

test("a refusal comes back as the lodge's own sentence, not a thrown error", async () => {
  fakeFetch(() => refused({ error: "softie already has a cron named 'digest'" }, 409));
  assert.deepEqual(await addWolf("softie", { schedule: "0 8 * * *", prompt: "x" }), {
    ok: false,
    error: "softie already has a cron named 'digest'",
  });
});

test("a network failure is the same quiet refusal as a bad answer", async () => {
  globalThis.fetch = async () => {
    throw new Error("offline");
  };
  assert.deepEqual(await removeWolf("softie", "digest"), { ok: false, error: "Couldn't reach the lodge. Try again." });
  assert.equal(await fetchWolves(), null);
  assert.equal(await fetchWolfFires(), null);
});

test("the list and the fires are read with no body", async () => {
  let calls = fakeFetch(() => ok({ tz: "UTC", channels: [], crons: [], errors: [] }));
  await fetchWolves();
  assert.deepEqual(calls[0], { url: "/api/wolves", method: "GET", body: undefined });
  calls = fakeFetch(() => ok({ fires: [{ wolt: "softie", name: "digest", ts: "x", link: null, manual: true }] }));
  const fires = await fetchWolfFires(25);
  assert.equal(calls[0].url, "/api/wolves/fires?limit=25");
  assert.equal(fires.length, 1);
});
