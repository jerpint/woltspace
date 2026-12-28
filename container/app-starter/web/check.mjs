// npm run check: the built app, with empty data on a free port, opened the way a person would. Nothing real is touched.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright-core";

let bad = 0;
const ok = (what, good, more = "") => {
  console.log(`${good ? "ok  " : "BAD "} ${what}${!good && more ? `: ${more}` : ""}`);
  if (!good) bad++;
};
const port = await new Promise((done) => {
  const s = createServer().listen(0, "127.0.0.1", () => {
    const p = s.address().port;
    s.close(() => done(p));
  });
});
const data = mkdtempSync(join(tmpdir(), "app-check-"));
const home = `http://127.0.0.1:${port}`;
const server = spawn("python3", ["server.py", "--port", port, "--data", data], {
  cwd: new URL("..", import.meta.url),
  stdio: ["ignore", "ignore", "inherit"],
});
let browser;
try {
  let first;
  for (let i = 0; i < 50 && !first; i++) {
    first = await fetch(`${home}/api/data`).catch(() => null);
    if (!first) await new Promise((r) => setTimeout(r, 100));
  }
  ok("the server answers", first?.ok);
  const { sections } = await first.json();
  const item = sections.flatMap((s) => s.items).find((i) => i.ask);
  const post = (body, kind = "application/json") =>
    fetch(`${home}/api/save`, { method: "POST", headers: { "Content-Type": kind }, body }).then((r) => r.status);
  ok("a file outside the build is not served", (await fetch(`${home}/server.py`)).status === 404);
  ok("a save for something unknown is refused", (await post('{"id":"no such thing","text":"x"}')) === 400);
  ok("a save from a plain web form is refused", (await post('{"id":"x","text":"x"}', "text/plain")) === 400);

  const exe = process.env.CHROME_PATH;
  browser = await (exe ? chromium.launch({ executablePath: exe }) : chromium.launch({ channel: "chrome" })).catch((e) => {
    if (exe) throw e;
    console.log("SKIPPED the browser part: no Chrome found. Install it, or set CHROME_PATH.");
  });
  for (const [size, width, height] of browser ? [["phone", 390, 844], ["desktop", 1400, 900]] : []) {
    const page = await browser.newPage({ viewport: { width, height } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const note = () => page.evaluate(() => window.woltScreen());
    const fits = () => page.evaluate(() => [...document.querySelectorAll("ion-content main")].every((m) => m.scrollWidth <= m.clientWidth));
    await page.goto(home);
    await page.locator("ion-tab-button").first().waitFor();
    for (const tab of await page.locator("ion-tab-button").all()) {
      await tab.click();
      await page.waitForTimeout(600);
      const n = await note();
      ok(`${size}: the tab "${n.title}" says what is on it`, n.title && n.note, JSON.stringify(n));
      ok(`${size}: the tab "${n.title}" fits the screen`, await fits());
    }
    if (item) {
      await page.goto(`${home}/list/${item.id}`);
      const field = page.locator("textarea").first();
      await field.fill(`typed on the ${size}`);
      await page.getByText("Saved", { exact: true }).waitFor({ timeout: 5000 });
      const n = await note();
      ok(`${size}: the note has the question and the answer`, n.note.includes(item.ask) && n.note.includes(`typed on the ${size}`), n.note);
      ok(`${size}: the note names the item`, n.title === item.title, n.title);
      ok(`${size}: the note is short enough`, n.note.length <= 600);
      ok(`${size}: an item fits the screen`, await fits());
      await page.reload();
      await field.waitFor();
      ok(`${size}: the answer is there after a reload`, (await field.inputValue()) === `typed on the ${size}`);
    }
    ok(`${size}: no errors on the page`, !errors.length, errors.join("; "));
    await page.close();
  }
} finally {
  await browser?.close();
  server.kill();
  rmSync(data, { recursive: true, force: true });
}
console.log(bad ? `${bad} to fix` : browser ? "All good" : "The server is good. The pages were NOT checked.");
process.exit(bad ? 1 : 0);
