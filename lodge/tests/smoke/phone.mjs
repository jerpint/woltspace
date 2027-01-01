// Synthetic Lodge smoke: builds to a temporary directory and talks only to mock.mjs.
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
  const openPage = async (options, path = "/") => {
    const context = await browser.newContext({ ...options, reducedMotion: "reduce" });
    await context.route("**/*", (route) =>
      route
        .request()
        .url()
        .startsWith(base + "/")
        ? route.continue()
        : route.abort(),
    );
    const page = await context.newPage();
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(base + path);
    return page;
  };
  const errors = [];
  const page = await openPage({
    viewport: { width: 390, height: 844 },
    hasTouch: true,
    isMobile: true,
  });
  await page.getByText("All good.", { exact: false }).last().waitFor();
  await page.getByText("All good.", { exact: false }).last().tap();
  await page.getByRole("region", { name: "Chat" }).waitFor();
  const input = page.locator("[data-composer] textarea");
  const send = async () => {
    const sent = page.waitForResponse((r) => r.url() === base + "/api/messages" && r.request().method() === "POST");
    await page.getByRole("button", { name: "Send", exact: true }).tap();
    assert.equal((await sent).status(), 200);
  };
  assert.equal(
    await input.evaluate((el) => el === document.activeElement),
    true,
    "Opening a chat focuses the composer",
  );
  await page.keyboard.insertText("A synthetic message");
  await send();
  await page.getByText("A synthetic message", { exact: true }).last().waitFor();
  await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await input.evaluate((el) => el === document.activeElement), true, "Send keeps the composer focused");
  assert.equal(await input.inputValue(), "");
  const followUp = "A follow-up without tapping the input";
  await page.keyboard.insertText(followUp);
  await send();
  await page.getByText(followUp, { exact: true }).last().waitFor();
  await page.getByRole("button", { name: "What rocky shows you" }).tap();
  const tray = page.getByRole("tablist", { name: "What rocky shows you" });
  await tray.waitFor();
  await tray.getByRole("tab", { name: "Plan" }).tap();
  await page.frameLocator('iframe[title="Plan"]').last().locator("h1").getByText("Plan page").waitFor();
  await tray.getByRole("button", { name: "Close Plan" }).tap();
  assert.equal(await tray.getByRole("tab", { name: "Plan" }).count(), 0);
  await tray.getByRole("button", { name: "Back to the chat" }).tap();
  await page.getByRole("region", { name: "Chat" }).waitFor();
  assert.equal(await input.evaluate((el) => el === document.activeElement), true, "Returning to chat restores focus");
  await page.context().close();

  for (const width of [1000, 1400]) {
    const desk = await openPage({ viewport: { width, height: 844 } }, "/#c=c1");
    const deskInput = desk.locator("[data-composer] textarea:visible");
    const focusedInput = deskInput.and(desk.locator(":focus"));
    const rocky = desk.getByRole("tab", { name: /rocky/i });
    await rocky.waitFor();
    await desk
      .getByText(/Sounds great, go ahead/)
      .filter({ visible: true })
      .first()
      .click();
    await desk.getByRole("tab", { name: /birch/i, selected: true }).waitFor();
    await focusedInput.waitFor({ timeout: 4000 });

    await rocky.click();
    await desk.getByRole("tab", { name: /rocky/i, selected: true }).waitFor();
    await focusedInput.waitFor({ timeout: 4000 });
    await deskInput.blur();
    await rocky.click();
    await focusedInput.waitFor({ timeout: 4000 });

    await desk.keyboard.insertText(`Sent using Enter at ${width}px`);
    const sent = desk.waitForResponse((r) => r.url() === base + "/api/messages" && r.request().method() === "POST");
    await desk.keyboard.press("Enter");
    assert.equal((await sent).status(), 200);
    assert.equal(
      await deskInput.evaluate((el) => el === document.activeElement),
      true,
      `Enter keeps focus at ${width}px`,
    );
    assert.equal(await deskInput.inputValue(), "");
    await desk.context().close();
  }

  assert.deepEqual(errors, [], "uncaught page errors");
  console.log("Lodge smoke passed: opening chats, switching tabs, sending, and returning from the tray");
} finally {
  if (browser) await browser.close();
  if (mock) await new Promise((resolve) => mock.close(resolve));
  await rm(dir, { recursive: true, force: true });
}
