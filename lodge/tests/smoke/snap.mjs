// Pictures of the page, to look at a change without a running lodge. Builds to a temporary directory, serves it from
// the made-up lodge in mock.mjs, and saves each screen at three widths into .snaps/ (not committed).
//   npm run snap                    every screen
//   npm run snap -- --only chat     the screens whose name has "chat" in it
//   npm run snap -- --out DIR       somewhere else than .snaps/
// Pictures differ between machines (fonts): compare only pictures taken in the same place, and for a PR take them
// in the Playwright container that matches the pinned version (see `npm run snap` in the README).
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { chromium } from "playwright";
import { mockLodge } from "./mock.mjs";

const WIDTHS = [
  { name: "390", width: 390, height: 844, phone: true },
  { name: "1000", width: 1000, height: 800 },
  { name: "1400", width: 1400, height: 900 },
];
// A screen: how to get there from a fresh page. `on` limits it to phone or desk; without it, every width.
const SCREENS = [
  { name: "home", go: async () => {} },
  { name: "chat", go: async (page, w) => (w.phone ? page.tap(FIRST_CHAT) : page.click(FIRST_CHAT)) },
  {
    name: "chat-tray",
    on: "phone",
    go: async (page) => {
      await page.tap(FIRST_CHAT);
      await page.getByRole("button", { name: "What rocky shows you" }).tap();
      await page.getByRole("tablist", { name: "What rocky shows you" }).waitFor();
    },
  },
];
const FIRST_CHAT = "text=All good.";
// One moment, one place, for every run: the same dates, times and sky in every picture.
const NOW = Date.parse("2026-01-15T15:00:00Z");

const arg = (name) => {
  const at = process.argv.indexOf(name);
  return at > 0 ? process.argv[at + 1] : "";
};
const only = arg("--only"),
  out = resolve(arg("--out") || ".snaps");
const dir = await mkdtemp(join(tmpdir(), "lodge-snap-"));
let mock, browser;
const failed = [];
try {
  const build = spawnSync(
    process.execPath,
    ["node_modules/vite/bin/vite.js", "build", "--outDir", dir, "--emptyOutDir", "--logLevel", "warn"],
    { stdio: "inherit" },
  );
  if (build.status !== 0) throw new Error("frontend build failed");
  mock = mockLodge(dir, NOW);
  await new Promise((done, fail) => {
    mock.once("error", fail);
    mock.listen(0, "127.0.0.1", done);
  });
  const base = `http://127.0.0.1:${mock.address().port}`;
  await mkdir(out, { recursive: true });
  browser = await chromium.launch({ headless: true });
  for (const w of WIDTHS)
    for (const s of SCREENS) {
      if (only && !s.name.includes(only)) continue;
      if (s.on === "phone" && !w.phone) continue;
      if (s.on === "desk" && w.phone) continue;
      // a fresh context each time: nothing remembered from the screen before
      const context = await browser.newContext({
        viewport: { width: w.width, height: w.height },
        deviceScaleFactor: 2,
        hasTouch: !!w.phone,
        isMobile: !!w.phone,
        reducedMotion: "reduce", // no picture taken halfway through a movement
        timezoneId: "UTC",
        locale: "en-US",
      });
      await context.route("**/*", (route) =>
        route.request().url().startsWith(`${base}/`) ? route.continue() : route.abort(),
      );
      const page = await context.newPage();
      await page.clock.setFixedTime(NOW);
      // the sky scatters its clouds and stars by chance: the same chance on every run
      await page.addInitScript(() => {
        let seed = 42;
        Math.random = () => {
          seed = (seed * 1664525 + 1013904223) % 4294967296;
          return seed / 4294967296;
        };
      });
      try {
        await page.goto(`${base}/`);
        await page.locator(FIRST_CHAT).last().waitFor();
        await s.go(page, w);
        await page.evaluate(() => document.fonts.ready);
        await page.waitForTimeout(400);
        await page.screenshot({ path: join(out, `${s.name}-${w.name}.png`), animations: "disabled" });
        console.log(`${s.name}-${w.name}.png`);
      } catch (e) {
        failed.push(`${s.name}-${w.name}: ${String(e.message).split("\n")[0]}`);
      }
      await context.close();
    }
} finally {
  if (browser) await browser.close();
  if (mock) await new Promise((done) => mock.close(done));
  await rm(dir, { recursive: true, force: true });
}
if (failed.length) {
  console.error(`could not take:\n  ${failed.join("\n  ")}`);
  process.exit(1);
}
console.log(`pictures in ${out}`);
