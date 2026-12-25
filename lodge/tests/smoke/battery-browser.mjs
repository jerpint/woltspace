// node tests/smoke/battery.mjs combined.json --browsers baseline.json
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";
import { build } from "vite";
import { webkit, chromium } from "playwright";
import { mockLodge } from "./mock.mjs";

function instrument() {
  let stats;
  window.startCounters = () => {
    stats = { timeout: 0, interval: 0, raf: 0, writes: 0, periods: {} };
  };
  window.startCounters();
  window.counters = () => stats;
  for (const [method, key] of Object.entries({
    setTimeout: "timeout",
    setInterval: "interval",
    requestAnimationFrame: "raf",
  })) {
    const original = window[method].bind(window);
    window[method] = (fn, ...args) => {
      if (typeof fn !== "function") return original(fn, ...args);
      return original(
        function (...params) {
          stats[key]++;
          if (key !== "raf") {
            const id = key + ":" + (args[0] ?? 0);
            stats.periods[id] = (stats.periods[id] ?? 0) + 1;
          }
          return fn.apply(this, params);
        },
        ...args,
      );
    };
  }
  const set = Storage.prototype.setItem;
  Storage.prototype.setItem = function (...args) {
    if (this === localStorage) stats.writes++;
    return set.apply(this, args);
  };
  window.simulateHidden = () => {
    Object.defineProperties(document, { visibilityState: { value: "hidden" }, hidden: { value: true } });
    document.dispatchEvent(new Event("visibilitychange"));
  };
}

async function metrics(cdp) {
  if (!cdp) return {};
  const { metrics } = await cdp.send("Performance.getMetrics");
  const keep = [
    "TaskDuration",
    "ScriptDuration",
    "LayoutDuration",
    "RecalcStyleDuration",
    "ProcessTime",
    "LayoutCount",
    "RecalcStyleCount",
  ];
  return Object.fromEntries(metrics.filter((m) => keep.includes(m.name)).map((m) => [m.name, m.value]));
}

async function sample(engine, state, base) {
  const browser = await engine.launch();
  try {
    const context = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
      serviceWorkers: "block",
    });
    await context.route("**/*", (r) =>
      r
        .request()
        .url()
        .startsWith(base + "/")
        ? r.continue()
        : r.abort(),
    );
    await context.routeWebSocket(/.*/, (socket) => socket.close());
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.addInitScript(instrument);
    let active = false;
    const net = { requests: 0, polls: 0, sessions: 0, site: 0, bodyBytes: 0, sockets: 0, wsFrames: 0 };
    const bodies = [];
    page.on("response", (r) => {
      if (!active || !r.url().startsWith(base + "/")) return;
      net.requests++;
      const key = { "/api/state": "polls", "/api/sessions": "sessions", "/api/site": "site" }[
        new URL(r.url()).pathname
      ];
      if (key) net[key]++;
      bodies.push(
        r
          .body()
          .then((body) => {
            net.bodyBytes += body.length;
          })
          .catch((e) => errors.push(e.message)),
      );
    });
    page.on("websocket", (ws) => {
      if (active) net.sockets++;
      for (const event of ["framesent", "framereceived"])
        ws.on(event, () => {
          if (active) net.wsFrames++;
        });
    });
    await page.goto(base + "/");
    const recent = page.locator('[aria-label="Recent"] button').first();
    await recent.waitFor();
    const chat = page.getByRole("region", { name: "Chat" });
    if (state !== "home") {
      await recent.tap();
      await page.getByText("All good.", { exact: false }).last().tap();
      await chat.waitFor();
    }
    const other = await context.newPage();
    await other.bringToFront();
    await delay(250);
    const behindTab = await page.evaluate(() => document.visibilityState);
    await other.close();
    await page.bringToFront();
    if (state === "hidden") await page.evaluate(() => window.simulateHidden());
    const cdp = engine === chromium ? await context.newCDPSession(page) : null;
    if (cdp) await cdp.send("Performance.enable");
    await delay(3000);
    const visibility = await page.evaluate(() => document.visibilityState);
    assert.equal(visibility, state === "hidden" ? "hidden" : "visible");
    const before = await metrics(cdp);
    await page.evaluate(() => window.startCounters());
    active = true;
    const startUTC = new Date().toISOString();
    const start = performance.now();
    await delay(60000);
    const elapsedMs = Math.round(performance.now() - start);
    const endUTC = new Date().toISOString();
    active = false;
    const after = await metrics(cdp);
    const stats = await page.evaluate(() => {
      const all = document.getAnimations();
      return {
        ...window.counters(),
        animations: all.length,
        running: all.filter((a) => a.playState === "running").length,
      };
    });
    await Promise.all(bodies);
    assert.equal(await page.evaluate(() => document.visibilityState), visibility);
    assert.equal(await chat.isVisible(), state !== "home");
    assert.deepEqual(errors, []);
    for (const key of Object.keys(after)) after[key] = +(after[key] - before[key]).toFixed(6);
    return { state, behindTab, visibility, startUTC, endUTC, elapsedMs, ...stats, ...net, ...after };
  } finally {
    await browser.close();
  }
}

function summarize(runs) {
  return runs[0].map((first, i) => {
    const row = { state: first.state };
    for (const key of Object.keys(first)) {
      if (typeof first[key] !== "number") continue;
      const values = runs.map((run) => run[i][key]).sort((a, b) => a - b);
      row[key] = {
        median: values[1],
        min: values[0],
        max: values[2],
        mean: +(values.reduce((a, b) => a + b) / values.length).toFixed(6),
      };
    }
    return row;
  });
}

export async function measureBrowsers(file, nodeFile) {
  assert(nodeFile && file !== nodeFile, "Provide a separate Node result as input");
  const node = JSON.parse(await readFile(nodeFile, "utf8"));
  const revision = execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim();
  execFileSync("git", ["diff", "--exit-code", node.revision, revision, "--", "src", "package-lock.json"]);
  const result = {
    revision,
    windowMs: 60000,
    node,
    method:
      "Three concurrent isolated browsers per repeat. hidden = simulated hidden chat, no engine throttling. behindTab records native visibility during a separate preflight. Animations sampled at end. Network counts local responses and body bytes. Direct mock only, WebSockets blocked. Chromium CDP duration and ProcessTime deltas in seconds. Missing metrics unavailable.",
  };
  const dir = await mkdtemp(process.cwd() + "/.battery-");
  const server = mockLodge(dir);
  try {
    await build({ logLevel: "error", build: { outDir: dir } });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    for (const engine of [webkit, chromium]) {
      const browser = await engine.launch();
      const version = browser.version();
      await browser.close();
      const runs = [];
      for (let i = 0; i < 3; i++) {
        const rows = await Promise.all(
          ["home", "chat", "hidden"].map((state) => sample(engine, state, "http://127.0.0.1:" + server.address().port)),
        );
        console.log(engine.name(), version, i + 1);
        console.table(rows.map(({ periods, ...row }) => row));
        runs.push(rows);
      }
      result[engine.name()] = { version, runs, summary: summarize(runs) };
      await writeFile(file, JSON.stringify(result, null, 2) + "\n");
    }
  } finally {
    server.close();
    await rm(dir, { recursive: true, force: true });
  }
}
