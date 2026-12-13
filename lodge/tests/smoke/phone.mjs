// Synthetic phone smoke: builds to a temporary directory and talks only to mock.mjs.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { mockLodge } from "./mock.mjs";

const dir = await mkdtemp(join(tmpdir(), "lodge-phone-smoke-"));
let mock, browser;
try {
  const build = spawnSync(
    process.execPath,
    ["node_modules/vite/bin/vite.js", "build", "--outDir", dir, "--emptyOutDir"],
    { stdio: "inherit" },
  );
  if (build.status !== 0) throw new Error("frontend build failed");
  mock = mockLodge(dir);
  await new Promise((resolve, reject) => {
    mock.once("error", reject);
    mock.listen(0, "127.0.0.1", resolve);
  });
  const base = `http://127.0.0.1:${mock.address().port}`;
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
    reducedMotion: "reduce",
  });
  await context.route("**/*", (route) =>
    route
      .request()
      .url()
      .startsWith(base + "/")
      ? route.continue()
      : route.abort(),
  );
  const page = await context.newPage(),
    errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(base + "/");
  await page.getByText("All good.", { exact: false }).last().waitFor();
  await page.getByText("All good.", { exact: false }).last().tap();
  await page.getByRole("region", { name: "Chat" }).waitFor();
  const input = page.locator("[data-composer] textarea");
  await input.fill("A synthetic message");
  const sent = page.waitForResponse((r) => r.url() === base + "/api/messages" && r.request().method() === "POST");
  await page.getByRole("button", { name: "Send", exact: true }).tap();
  assert.equal((await sent).status(), 200);
  await page.getByText("A synthetic message", { exact: true }).last().waitFor();
  await page.getByRole("button", { name: "What rocky shows you" }).tap();
  const tray = page.getByRole("tablist", { name: "What rocky shows you" });
  await tray.waitFor();
  await tray.getByRole("tab", { name: "Plan" }).tap();
  await page.frameLocator('iframe[title="Plan"]').last().locator("h1").getByText("Plan page").waitFor();
  await tray.getByRole("button", { name: "Close Plan" }).tap();
  assert.equal(await tray.getByRole("tab", { name: "Plan" }).count(), 0);
  await tray.getByRole("button", { name: "Back to the chat" }).tap();
  await page.getByRole("region", { name: "Chat" }).waitFor();
  assert.deepEqual(errors, [], "uncaught page errors");
  await context.close();
  console.log("Phone smoke passed: chat, send, tray, page and close");
} finally {
  if (browser) await browser.close();
  if (mock) await new Promise((resolve) => mock.close(resolve));
  await rm(dir, { recursive: true, force: true });
}
