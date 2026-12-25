// From lodge/ after npm ci: node tests/smoke/battery.mjs baseline.json
// Node fallback. No layout, CSS animation, browser throttling, or renderer.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { writeFile } from "node:fs/promises";
import { setTimeout as delay } from "node:timers/promises";
import { JSDOM, VirtualConsole } from "jsdom";
import { build } from "vite";
import { mockLodge } from "./mock.mjs";

const file = process.argv[2];
assert(file, "Provide an output JSON path");
if (process.argv[3] === "--browsers") {
  const { measureBrowsers } = await import("./battery-browser.mjs");
  await measureBrowsers(file, process.argv[4]);
} else await measureNode();

async function measureNode() {
  const bundle = await build({
    logLevel: "error",
    build: {
      write: false,
      rollupOptions: {
        input: "src/main.tsx",
        output: { format: "iife", codeSplitting: false },
      },
    },
  });
  const code = bundle.output.find((part) => part.isEntry).code;
  const server = mockLodge("public");
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const url = "http://127.0.0.1:" + server.address().port;
  async function measure(state) {
    const virtualConsole = new VirtualConsole();
    virtualConsole.on("jsdomError", (e) => {
      if (e.type !== "css parsing") throw e;
    });
    const { window: w } = new JSDOM('<div id="root"></div>', {
      url,
      virtualConsole,
      pretendToBeVisual: true,
      runScripts: "outside-only",
    });
    const doc = w.document;
    const errors = [];
    w.addEventListener("error", (e) => errors.push(e.message));
    Object.assign(w, {
      innerWidth: 390,
      innerHeight: 844,
      scrollTo() {},
      visualViewport: Object.assign(new w.EventTarget(), {
        height: 844,
        width: 390,
        offsetTop: 0,
        offsetLeft: 0,
        scale: 1,
      }),
      matchMedia: (media) => Object.assign(new w.EventTarget(), { media, matches: false }),
      ResizeObserver: class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
      TextEncoder,
      TextDecoder,
      Response,
      Request,
      Headers,
    });
    w.HTMLElement.prototype.scrollIntoView = w.HTMLElement.prototype.scrollTo = () => {};
    const counts = {
      timeout: 0,
      interval: 0,
      raf: 0,
      requests: 0,
      polls: 0,
      sessions: 0,
      site: 0,
      writes: 0,
      bodyBytes: 0,
      sockets: 0,
    };
    let active = false;
    const periods = {};
    const setItem = w.Storage.prototype.setItem;
    w.Storage.prototype.setItem = function (...args) {
      if (active && this === w.localStorage) counts.writes++;
      return setItem.apply(this, args);
    };
    for (const [name, key] of Object.entries({
      setTimeout: "timeout",
      setInterval: "interval",
      requestAnimationFrame: "raf",
    })) {
      const schedule = w[name].bind(w);
      w[name] = (fn, ...args) =>
        schedule(
          function (...params) {
            if (active) {
              counts[key]++;
              if (key !== "raf") {
                const period = key + ":" + (args[0] ?? 0);
                periods[period] = (periods[period] ?? 0) + 1;
              }
            }
            return fn.apply(this, params);
          },
          ...args,
        );
    }
    w.WebSocket = class {
      constructor() {
        if (active) counts.sockets++;
        errors.push("Unexpected socket in direct mode");
        throw Error(errors.at(-1));
      }
    };
    const pending = [];
    w.fetch = async (path, options) => {
      const target = new URL(path, url);
      if (target.origin !== url) throw Error("Nonlocal request blocked");
      const record = active;
      if (record) {
        counts.requests++;
        if (target.pathname === "/api/state") counts.polls++;
        if (target.pathname === "/api/sessions") counts.sessions++;
        if (target.pathname === "/api/site") counts.site++;
      }
      const res = fetch(target, { ...options, redirect: "error" });
      if (record)
        pending.push(
          res.then(async (r) => {
            assert(r.ok);
            counts.bodyBytes += (await r.clone().arrayBuffer()).byteLength;
          }),
        );
      return res;
    };
    try {
      w.eval(code);
      await delay(1500);
      if (state !== "home") doc.querySelector('[aria-label="Recent"] button').click();
      await delay(400);
      const preview = [...doc.querySelectorAll("*")].reverse().find((el) => el.textContent.includes("All good."));
      assert(doc.querySelector('[aria-label="Recent"]'), "Home did not load");
      const chat = '[role="region"][aria-label="Chat"]';
      assert(!doc.querySelector(chat));
      if (state !== "home") preview.click();
      await delay(1000);
      if (state === "hidden") {
        Object.defineProperty(doc, "visibilityState", { value: "hidden" });
        Object.defineProperty(doc, "hidden", { value: true });
        doc.dispatchEvent(new w.Event("visibilitychange"));
      }
      await delay(3000);
      const check = () => {
        assert.equal(Boolean(doc.querySelector(chat)), state !== "home");
        assert.deepEqual(errors, []);
      };
      check();
      const startUTC = new Date().toISOString();
      const start = performance.now();
      active = true;
      await delay(60000);
      active = false;
      const elapsedMs = Math.round(performance.now() - start);
      const endUTC = new Date().toISOString();
      await Promise.all(pending);
      check();
      return { state, startUTC, endUTC, elapsedMs, ...counts, periods };
    } finally {
      w.close();
    }
  }

  try {
    const states = ["home", "chat", "hidden"];
    const runs = [];
    for (let i = 0; i < 3; i++) {
      const rows = await Promise.all(states.map(measure));
      console.table(rows.map(({ periods, ...row }) => row));
      runs.push(rows);
    }
    const summary = states.map((state, index) => {
      const row = { state };
      for (const key of Object.keys(runs[0][index]).slice(3, -1)) {
        const values = runs.map((run) => run[index][key]);
        const mean = values.reduce((a, b) => a + b) / values.length;
        row[key] =
          mean.toFixed(1) +
          " / " +
          values.sort((a, b) => a - b)[1] +
          " [" +
          Math.min(...values) +
          "-" +
          Math.max(...values) +
          "]";
      }
      return row;
    });
    console.table(summary);
    await writeFile(
      file,
      JSON.stringify(
        {
          method:
            "Node/jsdom fallback, concurrent states, hidden chat, unthrottled timers, fetch response payload only. No CPU, paint, WebSocket frame or energy data.",
          revision: execFileSync("git", ["rev-parse", "HEAD"], { encoding: "utf8" }).trim(),
          node: process.version,
          engine: "jsdom 26.1.0",
          windowMs: 60000,
          runs,
          meanMedianRange: summary,
        },
        null,
        2,
      ) + "\n",
    );
  } finally {
    server.close();
  }
}
