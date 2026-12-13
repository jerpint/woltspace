// A made-up Lodge for the browser smoke. It only listens on loopback and keeps data in memory.
import http from "node:http";
import { readFile } from "node:fs/promises";
import { join, normalize } from "node:path";

// `at` (ms) fixes "now" for pictures that must come out the same on every run.
export function mockLodge(root, at = Date.now()) {
  const me = "owner@example.com",
    now = at / 1000 - 3600;
  const messages = [
    { id: "c1", n: 1, at: now, kind: "human", email: me, text: "hey raccoon, status?" },
    {
      id: "m2",
      n: 2,
      at: now + 60,
      kind: "wolt",
      wolt: "rocky",
      creature: "raccoon",
      owner: me,
      text: "All good. Here is the plan.",
      thread: "c1",
      page: { id: "pg1", title: "Plan", v: 1 },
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
      wolts: [{ wolt: "rocky", creature: "raccoon", owner: me }],
    },
    looks: {},
    working: {},
    working_in: {},
    seen: {},
    tabs: [],
    who_default: "out",
    main: null,
    pages: {},
    names: {},
    groups: {},
    reactions: {},
    rx: 0,
    terminals: {},
    status: {},
    layout: [{ type: "strip" }, { type: "search" }, { type: "chats", title: "Recent", limit: 30 }],
    who: { c1: { rocky: "in" } },
    active: ["rocky"],
  };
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
    if (req.method === "POST") {
      let text = "";
      for await (const chunk of req) text += chunk;
      if (url.pathname === "/api/messages") {
        const body = JSON.parse(text || "{}");
        messages.push({
          id: "sent-" + messages.length,
          n: messages.length + 1,
          at: Date.now() / 1000,
          kind: "human",
          email: me,
          text: body.text,
          cid: body.cid,
          thread: body.thread,
        });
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
