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
// A screen: how to get there from a fresh page. `on` limits which widths take it: "phone" (390), "desk" (1000 and
// 1400), one exact width ("1400"), or a list of either ("390,1400"). Without `on`, every width.
const SCREENS = [
  { name: "home", go: async () => {} },
  { name: "chat", go: async (page, w) => openFirstChat(page, w) },
  {
    // a voice note whose words arrived (Voice in Message.tsx): birch's thread, not rocky's, so it is
    // never the "chat" screen above by coincidence of which chat is newest
    name: "chat-voice",
    go: async (page, w) => tap(page, w, page.locator("text=Sounds great").last()),
  },
  {
    name: "chat-tray",
    on: "phone",
    go: async (page) => {
      await page.tap(FIRST_CHAT);
      await page.getByRole("button", { name: "What rocky shows you" }).tap();
      await page.getByRole("tablist", { name: "What rocky shows you" }).waitFor();
    },
  },
  {
    // the wolt's card (Profile.tsx): a phone taps a wolt straight on the home screen's strip; a wider screen opens
    // the Wolts page first (its tiles open the same card)
    name: "card",
    go: async (page, w) => openWoltCard(page, w),
  },
  {
    // the Settings part of the same card (WoltSettings.tsx): rename, engine and model, scrolled into view
    name: "wolt-settings",
    go: async (page, w) => {
      await openWoltCard(page, w);
      const rename = page.getByRole("button", { name: "Rename" });
      await rename.waitFor();
      await rename.scrollIntoViewIfNeeded();
    },
  },
  {
    // tapping an engine pill to something other than the wolt's own asks first (EngineConfirm, WoltSettings.tsx)
    name: "wolt-engine-confirm",
    go: async (page, w) => {
      await openWoltCard(page, w);
      await tap(page, w, page.getByRole("button", { name: /OpenCode/ }));
      await page.getByRole("dialog", { name: "Change the engine?" }).waitFor();
    },
  },
  {
    // the read-only Memory part, further down the same card (WoltSettings.tsx)
    name: "wolt-memory",
    go: async (page, w) => {
      await openWoltCard(page, w);
      const identity = page.getByText("Identity", { exact: true });
      await identity.waitFor();
      await identity.scrollIntoViewIfNeeded();
    },
  },
  {
    // the sessions sheet (SessionSheet, Profile.tsx): open from a chat's own session note
    name: "sessions",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await tap(page, w, page.getByRole("button", { name: /New session/ }));
      await tap(page, w, page.getByRole("button", { name: "Sessions", exact: true }));
      await page.getByRole("dialog", { name: "Sessions" }).waitFor();
    },
  },
  {
    // the new-chat sheet (ToSheet, NewChat.tsx)
    name: "new-chat",
    go: async (page, w) => {
      if (w.name === "1400") {
        await page.keyboard.press("Control+k");
        await page.getByText("New chat", { exact: true }).click();
      } else {
        if (w.name === "1000") await tap(page, w, page.getByRole("button", { name: "Messages", exact: false }));
        await tap(page, w, page.getByRole("button", { name: "New chat", exact: true }));
      }
      await page.getByRole("dialog", { name: "New message" }).waitFor();
    },
  },
  {
    // the ☰ menu (Menu.tsx): on a desk (≥1100) its own button opens the command menu instead (see "command-menu")
    name: "menu",
    on: "390,1000",
    go: async (page, w) => {
      await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
      await page.getByRole("button", { name: "Add an agent" }).waitFor();
    },
  },
  {
    // the Wolts page (WoltsPage, Lodge.tsx)
    name: "wolts",
    go: async (page, w) => {
      if (w.phone) {
        await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
        await tap(page, w, page.getByRole("button", { name: "Wolts", exact: false }));
      } else {
        await tap(page, w, page.getByRole("button", { name: "Wolts", exact: true }));
      }
      await page.getByRole("heading", { name: "your wolts" }).waitFor();
    },
  },
  {
    // one app's detail (AppDetail, Tray.tsx): reached the same way as "wolts" above — the rail's own "Apps"
    // button on a desk, the ☰ menu's "Apps" row on a phone — neither goes near the lodge map
    name: "apps",
    go: async (page, w) => {
      if (w.phone) {
        await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
        await tap(page, w, page.getByRole("button", { name: "Apps", exact: true }));
      } else {
        await tap(page, w, page.getByRole("button", { name: "Apps", exact: true }));
      }
      await page.getByRole("dialog", { name: "Apps" }).waitFor();
      await tap(page, w, page.getByRole("button", { name: "woodshop: manage" }));
      await page.getByRole("button", { name: "Logs" }).waitFor();
    },
  },
  // The lodge map (LodgeMap.tsx) is left out: opening it full screen (the menu's "The lodge map" row on a phone, or
  // the desk's own rail button) hangs the headless browser outright in this harness — the embedded map on the
  // medium-width home screen renders fine, so it is not Pixi/WebGL itself, just the full-screen open path. Confirmed
  // by hand, not chased further — see REPORT.md.
  // The new-wolt sheet (NewWoltSheet, NewWolt.tsx) is left out for the same reason, with no way around it this
  // time: its only opener is the "Make a new wolt" button drawn on LodgeMap.tsx itself (local `making` state,
  // nothing lifted to App.tsx) — no command-menu entry, no Home/Wolts button, no hash/query route. Reaching it
  // means opening the map first. See REPORT.md, Pass 3.
  {
    // the wolves sheet (WolvesSheet, Wolves.tsx): the ☰ menu's row on a phone, the rail's own icon on a desk
    name: "wolves",
    go: async (page, w) => {
      if (w.phone) {
        await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
        await tap(page, w, page.getByRole("button", { name: "Wolves", exact: true }));
      } else {
        await tap(page, w, page.getByRole("button", { name: "Wolves", exact: true }));
      }
      await page.getByRole("dialog", { name: "Wolves" }).waitFor();
    },
  },
  {
    // the command menu (Palette, Dock.tsx, cmdk): only exists at 1100 and wider
    name: "command-menu",
    on: "1400",
    go: async (page) => {
      await page.keyboard.press("Control+k");
      await page.getByPlaceholder("Open a chat, a site, a terminal… or move this tab").waitFor();
    },
  },
  {
    // the chat/terminal switch (FaceSwitch, Dock.tsx): only there at 1100 and wider; the page's own CSP keeps the
    // terminal un-framed, so this is always the simple "chat · terminal ↗" link, never the two-way toggle
    name: "terminal-switch",
    on: "1400",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await page.getByText("terminal ↗", { exact: true }).waitFor();
    },
  },
  {
    // message actions (React.tsx Reactable), held: a real phone hold. On a desk the same menu opens with a
    // right-click, but that didn't come up reliably under Playwright here, so this stays phone-only; see REPORT.md.
    name: "message-actions",
    on: "phone",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await holdMessage(page, w);
      await page.getByRole("menu", { name: "Message actions" }).waitFor();
    },
  },
  {
    // who reacted (Reactions/ReactedSheet, React.tsx)
    name: "who-reacted",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await tap(page, w, page.getByRole("button", { name: /^Reactions:/ }).first());
      await page.getByRole("dialog", { name: "Who reacted" }).waitFor();
    },
  },
  // Message info (InfoSheet, React.tsx) is left out: tapping "Info" in the message actions menu reliably does
  // nothing in this harness (the menu stays open, no dialog), where every other item in the same menu works. Not
  // chased further; see REPORT.md.
  {
    // the invite window (LinkModal, InviteModal.tsx): only on a phone and a 900–1099 screen (a desk has no menu)
    name: "invite",
    on: "390,1000",
    go: async (page, w) => {
      await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
      // its row's accessible name also carries a line of help text after the label, so no exact match here
      await tap(page, w, page.getByRole("button", { name: /^Invite humans/ }));
      await page.getByRole("dialog", { name: "Invite humans" }).waitFor();
    },
  },
  {
    // add an agent (AddAgentSheet, AddAgent.tsx): same reach as "invite", not wired up on a desk
    name: "add-agent",
    on: "390,1000",
    go: async (page, w) => {
      await tap(page, w, page.getByRole("button", { name: "Menu", exact: true }));
      // same deal: a trailing help line is part of the row's accessible name
      await tap(page, w, page.getByRole("button", { name: /^Add an agent/ }));
      await page.getByRole("dialog", { name: "Add an agent" }).waitFor();
    },
  },
  {
    // a file opened in the viewer (FileView.tsx: Quick Look for a file the page can read)
    name: "file-viewer",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await tap(page, w, page.getByText("notes.md", { exact: true }).last());
      await page.getByRole("dialog", { name: "notes.md" }).waitFor();
    },
  },
  {
    // a page opened in the viewer (PageViewer, Page.tsx): the "full screen" corner of the page card in the chat
    name: "page-viewer",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await tap(page, w, page.getByRole("button", { name: "Full screen" }));
      await page.getByRole("dialog", { name: "Plan" }).waitFor();
    },
  },
  {
    // the voice recorder without a microphone (Listening.tsx): a fake getUserMedia (see addInitScript below) lets
    // it open for real instead of showing the "mic isn't allowed" banner
    name: "voice-recorder",
    go: async (page, w) => {
      await openFirstChat(page, w);
      await tap(page, w, page.getByRole("button", { name: "Talk", exact: true }));
      await page.getByRole("dialog", { name: "Listening" }).waitFor();
    },
  },
];
const FIRST_CHAT = "text=All good.";
// One moment, one place, for every run: the same dates, times and sky in every picture.
const NOW = Date.parse("2026-01-15T15:00:00Z");

const tap = (_page, w, locator) => (w.phone ? locator.tap() : locator.click());
const openFirstChat = (page, w) => tap(page, w, page.locator(FIRST_CHAT).last());
// rocky's card (Profile.tsx): a phone taps it straight on the home screen's strip; a wider screen opens the Wolts
// page first (its tiles open the same card)
async function openWoltCard(page, w) {
  if (w.phone) {
    await tap(page, w, page.getByRole("button", { name: /^rocky:/ }).first());
  } else {
    await tap(page, w, page.getByRole("button", { name: "Wolts", exact: true }));
    const wolts = page.getByRole("heading", { name: "your wolts" }).locator("xpath=..");
    await wolts.waitFor();
    // the wolts page's own tile, scoped away from any other "rocky" button still around on the page
    await tap(page, w, wolts.getByRole("button", { name: "rocky" }));
  }
  await page.getByRole("dialog", { name: "rocky" }).waitFor();
}
// a real hold: Chromium needs genuine Touch/TouchEvent objects, not a bare dispatchEvent eventInit
async function holdMessage(page, w) {
  const bubble = page.locator("[data-react-own]", { hasText: "All good" }).last();
  if (!w.phone) return bubble.click({ button: "right" });
  await bubble.evaluate((el) => {
    const r = el.getBoundingClientRect(),
      x = r.left + r.width / 2,
      y = r.top + r.height / 2;
    const t = new Touch({ identifier: 1, target: el, clientX: x, clientY: y, pageX: x, pageY: y });
    el.dispatchEvent(
      new TouchEvent("touchstart", { bubbles: true, cancelable: true, touches: [t], changedTouches: [t] }),
    );
  });
  await page.waitForTimeout(500); // longer than React.tsx's HOLD_MS (420ms)
  await bubble.evaluate((el) => {
    el.dispatchEvent(new TouchEvent("touchend", { bubbles: true, cancelable: true, touches: [], changedTouches: [] }));
  });
}
const onTags = (s) => (Array.isArray(s.on) ? s.on : (s.on || "").split(",").filter(Boolean));
const wants = (s, w) => {
  const tags = onTags(s);
  return !tags.length || tags.some((t) => t === w.name || (t === "phone" && w.phone) || (t === "desk" && !w.phone));
};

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
      if (!wants(s, w)) continue;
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
      // no real microphone in the container: a silent track instead of Chromium's permission dialog, so the recorder
      // (Listening.tsx) opens for real instead of showing "the mic isn't allowed". Silent, not a tone: a real signal
      // moves its own waveform by real time, which a fixed clock does not freeze, so the picture would never repeat.
      await page.addInitScript(() => {
        navigator.mediaDevices.getUserMedia = async () => new AudioContext().createMediaStreamDestination().stream;
      });
      try {
        await page.goto(`${base}/`);
        await page.locator(FIRST_CHAT).last().waitFor();
        // the desk's dock opens a page's own tab beside the chat as soon as it loads it (GET /api/page): let that
        // settle before acting, or its split against the chat comes out a different width from one run to the next
        await page.waitForLoadState("networkidle");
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
