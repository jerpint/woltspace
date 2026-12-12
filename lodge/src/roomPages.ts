// The room's side of pages: what the shared page viewer is handed (ctx.pages), so the viewer itself never calls a server.
import { call, relayRoom } from "./relay";
import { send } from "./room";
import type { Got } from "./pages.js";
import type { PageDoor } from "./Message";

// a page's contents, "missing" when the room has no such page, null when it couldn't be reached
const get = async (url: string): Promise<Got> => {
  const r = await (relayRoom ? call(url) : fetch(url, { cache: "no-store" })).catch(() => null);
  if (r && r.status === 404) return "missing";
  return r && r.ok ? ((await r.json().catch(() => null)) as Got) : null;
};

export const roomPages: PageDoor = {
  get: (id, after, v) => get(`/api/page?id=${encodeURIComponent(id)}&after=${after}&v=${v}`),
  change: (body) => send("/api/page", { method: "POST", headers: { "Content-Type": "application/json" }, body }),
};
