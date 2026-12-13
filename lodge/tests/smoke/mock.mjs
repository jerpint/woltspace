// A made-up Lodge for the browser smoke. It only listens on loopback and keeps data in memory.
import http from "node:http";
import { readFile } from "node:fs/promises";
import { join, normalize } from "node:path";

// Small files served straight from memory, for messages whose file opens in the in-app viewer (FileView.tsx).
const MOCK_FILES = {
  "notes.md": {
    type: "text/markdown",
    body: `# Deck repair notes

Boards 4 and 5 had rot along the north edge. Replaced with fresh oak, sanded the
whole run, and gave it one coat of varnish. Left the stain to cure overnight.

Still to do:
- second coat of varnish
- re-hang the gate
- sweep the sawdust before the rain
`,
  },
};

// `at` (ms) fixes "now" for pictures that must come out the same on every run.
export function mockLodge(root, at = Date.now()) {
  const me = "owner@example.com",
    now = at / 1000 - 3600;
  const wolts = [
    { wolt: "rocky", creature: "raccoon", owner: me },
    {
      wolt: "birch",
      creature: "beaver",
      owner: me,
      role: "keeps the woodshop app",
      description: "Fixes what's broken, one board at a time.",
    },
    { wolt: "pip", creature: "otter", owner: me },
    { wolt: "nell", creature: "wolf", owner: me },
    { wolt: "shadow", creature: "dog", owner: me },
  ];
  // the one session rocky's chat talks to now: a terminal link (chatTerminal.ts matches on the URL's own
  // `session` query, so this alone is enough for the chat's terminal switch to show) and a session note that
  // gives the chat a resolved session name (opens.ts / Message.tsx SessionNote -> the sessions sheet)
  const session = "rocky-fuzzy-dam-abc123";
  const terminal = `https://relay.example.test/tui?session=${session}`;
  const messages = [
    { id: "c1", n: 1, at: now, kind: "human", email: me, text: "hey raccoon, status?" },
    {
      id: "note1",
      n: 2,
      at: now + 60,
      kind: "wolt",
      wolt: "rocky",
      creature: "raccoon",
      owner: me,
      thread: "c1",
      meta: { note: "new", session },
      text: "Starting a fresh session for the deck repair.",
    },
    {
      id: "file1",
      n: 3,
      at: now + 120,
      kind: "wolt",
      wolt: "rocky",
      creature: "raccoon",
      owner: me,
      thread: "c1",
      text: "Notes from today:",
      files: [{ name: "notes.md", type: "md", url: "/mock-files/notes.md", size: 812 }],
    },
    // kept last in this thread: the Home list's preview, and the "chat" screen's own anchor, both read it off here
    {
      id: "m2",
      n: 4,
      at: now + 180,
      kind: "wolt",
      wolt: "rocky",
      creature: "raccoon",
      owner: me,
      text: "All good. Here is the plan.",
      thread: "c1",
      page: { id: "pg1", title: "Plan", v: 1 },
      terminal,
    },
    { id: "c3", n: 5, at: now - 1800, kind: "human", email: me, text: "birch, how's the deck repair coming along?" },
    {
      id: "m7",
      n: 6,
      at: now - 1700,
      kind: "wolt",
      wolt: "birch",
      creature: "beaver",
      owner: me,
      thread: "c3",
      text:
        "Slower than I hoped, but it's coming together. The north edge had two boards gone soft from last " +
        "winter's rain pooling against the rail, so I pulled those, let the frame dry a day, and swapped in fresh " +
        "oak cut to match the old boards. Sanded the whole run so the new wood doesn't sit higher than the old, " +
        "then put down one coat of varnish before the light went. It'll want a second coat and the gate re-hung " +
        "before I call it done, but the soft spot is gone and it'll outlast the rest of the deck now.",
    },
    { id: "m7r", n: 7, at: now - 1690, kind: "human", email: me, thread: "m7", text: "Nice, thanks birch!" },
    {
      id: "m8",
      n: 8,
      at: now - 1600,
      kind: "wolt",
      wolt: "birch",
      creature: "beaver",
      owner: me,
      thread: "c3",
      text: 'Here\'s the patch I ended up with:\n\n```python\ndef patch(board):\n    return board.replace("rot", "oak")\n```',
    },
    {
      id: "m9",
      n: 9,
      at: now - 1500,
      kind: "wolt",
      wolt: "birch",
      creature: "beaver",
      owner: me,
      thread: "c3",
      text: "Supplies used:\n\n| Item | Qty | Cost |\n| --- | --- | --- |\n| Oak board | 4 | $38 |\n| Screws | 20 | $6 |\n| Varnish | 1 | $14 |",
    },
    { id: "c5", n: 10, at: now - 900, kind: "human", email: me, text: "nell, can you check the week's schedule?" },
    {
      id: "c6",
      n: 11,
      at: now - 600,
      kind: "human",
      email: me,
      text: "let's plan the gathering",
      title: "the gathering",
    },
    {
      id: "g1",
      n: 12,
      at: now - 540,
      kind: "wolt",
      wolt: "pip",
      creature: "otter",
      owner: me,
      thread: "c6",
      text: "I'll lead on logistics.",
    },
    {
      id: "g2",
      n: 13,
      at: now - 480,
      kind: "wolt",
      wolt: "nell",
      creature: "wolf",
      owner: me,
      thread: "c6",
      text: "I'll check everyone's free evenings.",
    },
  ];
  const state = {
    version: "mock",
    title: "lodge",
    me,
    host: me,
    lodge: true,
    members: {
      people: [{ email: me, name: "owner", color: "#b85c38" }],
      wolts,
    },
    looks: {},
    working: { nell: true },
    working_in: { nell: ["c5"] },
    seen: {},
    tabs: [],
    who_default: "out",
    main: null,
    pages: {},
    names: {},
    groups: { c6: { gid: "c6", lead: "pip", members: ["pip", "birch", "nell"], closed: false } },
    reactions: {
      m2: [
        { who: `p:${me}`, emoji: "👍" },
        { who: "w:birch", emoji: "❤️" },
      ],
    },
    rx: 0,
    terminals: {},
    status: { nell: { now: "checking the week's schedule" } },
    layout: [
      { type: "strip" },
      { type: "search" },
      { type: "waiting", title: "Waiting on you" },
      { type: "working", title: "Working now" },
      { type: "grid", title: "Your wolts" },
      { type: "chats", title: "Recent", limit: 30 },
    ],
    who: { c1: { rocky: "in" }, c3: { birch: "in" }, c5: { nell: "in" } },
    active: ["rocky", "birch", "pip", "nell", "shadow"],
  };
  // one made-up app, running and shared (birch's own woodshop app, already named in its role above), so the
  // tray's AppDetail sheet (Tray.tsx) has something to show: Open, Restart, Stop, Stop sharing and Logs all render
  const apps = [
    {
      name: "woodshop",
      description: "Tracks lumber, cuts and the weekly plan.",
      emoji: "🪵",
      keeper: "birch",
      running: true,
      url: "https://woodshop.example.test/",
      shared: "https://woodshop.example.test/s/abc123",
    },
  ];
  // The wolves sheet (Wolves.tsx): rocky wakes up on weekday mornings, birch has a weekly post and a one-off
  // that failed last time (its own row shows the error, in red, under the schedule's own words).
  const wolves = [
    {
      wolt: "rocky",
      name: "rocky-morning",
      schedule: "0 9 * * 1-5",
      at: null,
      prompt: "Check the overnight builds and summarize anything broken.",
      notify: "telegram",
      next_run: "2026-01-16T09:00:00-05:00",
      last_run: "2026-01-15T09:00:00-05:00",
      error: null,
    },
    {
      wolt: "birch",
      name: "birch-weekly",
      schedule: "0 8 * * 1",
      at: null,
      prompt: "Post the week's lumber order to the group.",
      notify: null,
      next_run: "2026-01-19T08:00:00-05:00",
      last_run: null,
      error: null,
    },
    {
      wolt: "birch",
      name: "birch-seal",
      schedule: null,
      at: "2026-01-20T14:00",
      prompt: "Remind me to seal the deck before the forecast rain.",
      notify: "slack",
      next_run: "2026-01-20T14:00:00-05:00",
      last_run: null,
      error: "the lodge couldn't reach Slack last time",
    },
  ];
  const fires = [
    { wolt: "rocky", name: "rocky-morning", ts: "2026-01-15T09:00:00", link: terminal, manual: false },
    { wolt: "rocky", name: "rocky-morning", ts: "2026-01-14T09:00:00", link: null, manual: false },
  ];
  return http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://localhost");
    const json = (value) => {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify(value));
    };
    if (req.method === "GET" && url.pathname === "/api/state")
      return json({ ...state, messages: messages.filter((m) => m.n > Number(url.searchParams.get("after") || 0)) });
    if (req.method === "GET" && url.pathname === "/api/page")
      return json({ v: 1, title: "Plan", by: "rocky", html: "<h1>Plan page</h1>", changes: [] });
    // a room that is shared, so the menu's "Share" row offers "Invite humans" (InviteModal.tsx)
    if (req.method === "GET" && url.pathname === "/api/link")
      return json({
        linked: true,
        invite: "https://shellphone.example/invite/abc123",
        guests: 2,
        relay: "a tunnel",
        via: "tunnel",
        link: "https://shellphone.example/room/owner-own-link",
        fixed: false,
      });
    if (req.method === "GET" && url.pathname === "/api/apps") return json({ apps });
    if (req.method === "GET" && url.pathname === "/api/wolves")
      return json({ tz: "America/Toronto", channels: ["telegram", "slack"], crons: wolves, errors: [] });
    if (req.method === "GET" && url.pathname === "/api/wolves/fires") return json({ fires });
    if (req.method === "GET" && url.pathname === "/api/apps/logs") {
      const a = apps.find((x) => x.name === url.searchParams.get("name"));
      return json({ lines: a ? [`${a.name}: started`, `${a.name}: watching the lumber log`] : [] });
    }
    if (req.method === "GET" && url.pathname.startsWith("/mock-files/")) {
      const f = MOCK_FILES[url.pathname.slice("/mock-files/".length)];
      if (!f) {
        res.writeHead(404);
        return res.end();
      }
      res.writeHead(200, { "content-type": f.type });
      return res.end(f.body);
    }
    if (req.method === "POST") {
      let text = "";
      for await (const chunk of req) text += chunk;
      if (url.pathname === "/api/messages") {
        const body = JSON.parse(text || "{}");
        messages.push({
          id: `sent-${messages.length}`,
          n: messages.length + 1,
          at: Date.now() / 1000,
          kind: "human",
          email: me,
          text: body.text,
          cid: body.cid,
          thread: body.thread,
        });
      }
      // "Add an agent" (AddAgent.tsx): a fresh invite message to show, instead of its error state
      if (url.pathname === "/api/agent-invite")
        return json({ text: "shellphone join --code sunlit-otter-4821", minutes: 15 });
      if (url.pathname === "/api/apps/change") {
        const body = JSON.parse(text || "{}");
        const a = apps.find((x) => x.name === body.name);
        if (!a) return json({ error: "no such app" });
        if (body.change === "start") a.running = true;
        if (body.change === "stop") a.running = false;
        if (body.change === "share") a.shared = "https://woodshop.example.test/s/abc123";
        if (body.change === "unshare") a.shared = undefined;
        // "restart" changes nothing an app list cares about
        return json({ app: a });
      }
      return json({ ok: true });
    }
    if (url.pathname.startsWith("/api/")) return json({});
    const name = normalize(url.pathname).replace(/^[/\\]+/, "");
    const file = name ? join(root, name) : join(root, "index.html");
    try {
      const data = await readFile(file);
      const type = file.endsWith(".js")
        ? "text/javascript"
        : file.endsWith(".css")
          ? "text/css"
          : file.endsWith(".html")
            ? "text/html"
            : "application/octet-stream";
      res.writeHead(200, { "content-type": type });
      res.end(data);
    } catch {
      res.writeHead(404);
      res.end();
    }
  });
}
