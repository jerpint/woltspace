// LodgeTeams.tsx: the lodge's teams (the list, a team's room, its settings).
// The real component in a disposable DOM, a fake fetch standing in for the lodge server's three team calls.
import test from "node:test";
import assert from "node:assert/strict";
import { JSDOM } from "jsdom";
import React, { act } from "react";
import { createServer } from "vite";

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "https://lodge.example/" });
const GLOBALS = [
  "window",
  "document",
  "navigator",
  "HTMLElement",
  "Node",
  "Event",
  "MouseEvent",
  "localStorage",
  "Element",
  "KeyboardEvent",
  "CustomEvent",
  "FocusEvent",
  "MutationObserver",
  "NodeFilter",
  "getComputedStyle",
  "DocumentFragment",
  "location",
];
for (const key of GLOBALS)
  Object.defineProperty(globalThis, key, {
    value:
      typeof dom.window[key] === "function" && key === "getComputedStyle"
        ? dom.window[key].bind(dom.window)
        : dom.window[key],
    configurable: true,
  });
globalThis.addEventListener = dom.window.addEventListener.bind(dom.window);
globalThis.removeEventListener = dom.window.removeEventListener.bind(dom.window);
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

// the lodge's own server, as far as teams go
const WOLTS = [
  { mailbox_id: 1, wolt: "astre" },
  { mailbox_id: 2, wolt: "becky" },
  { mailbox_id: 3, wolt: "softie" },
];
let lodge;
const reset = () => {
  lodge = {
    directory: 200, // the status the list answers with
    room: 200, // …and a room, read or posted to
    teams: [{ team_id: 7, name: "Builders", lead: 1, members: [1, 3] }],
    posts: [
      {
        id: 1,
        parent_id: null,
        created_at: 1700000000,
        author: "owner",
        source: "lodge",
        text: "first",
        mode: "lead",
        queued: 1,
        received: ["astre"],
      },
      {
        id: 2,
        parent_id: 1,
        created_at: 1700000100,
        author: "astre",
        source: "session",
        text: "an answer",
        mode: "quiet",
        queued: 0,
      },
    ],
    saved: [],
    posted: [],
  };
};
reset();
const name = (id) => WOLTS.find((w) => w.mailbox_id === id).wolt;
const members = (t) =>
  t.members.map((id) => ({ mailbox_id: id, wolt: name(id), role: id === t.lead ? "lead" : "member" }));
const answer = (status, data) => ({ ok: status < 400, status, json: async () => data, headers: new Headers() });
globalThis.fetch = async (url, init) => {
  const at = new URL(String(url), "https://lodge.example"),
    id = Number(at.searchParams.get("team_id")),
    body = init?.body ? JSON.parse(init.body) : null;
  if (at.pathname === "/api/teams/directory") {
    if (lodge.directory !== 200) return answer(lodge.directory, { error: "no" });
    return answer(200, {
      teams: lodge.teams.map((t) => ({
        team_id: t.team_id,
        name: t.name,
        lead: name(t.lead),
        members: members(t).map(({ wolt, role }) => ({ wolt, role })),
      })),
    });
  }
  if (at.pathname === "/api/teams/settings") {
    if (body) {
      lodge.saved.push(body);
      if (body.name === "refuse me") return answer(409, { error: "refused" });
      let team = lodge.teams.find((t) => t.team_id === body.team_id);
      if (!team) {
        team = { team_id: 8 };
        lodge.teams.push(team);
      }
      Object.assign(team, { name: body.name, lead: body.lead, members: body.members });
      return answer(200, { team: { ...team, members: members(team) }, options: WOLTS });
    }
    const team = lodge.teams.find((t) => t.team_id === id);
    return answer(200, { team: team ? { ...team, members: members(team) } : null, options: WOLTS });
  }
  if (at.pathname === "/api/teams/room") {
    const team = lodge.teams.find((t) => t.team_id === (body ? body.team_id : id));
    if (body) {
      lodge.posted.push(body);
      if (lodge.room !== 200) return answer(lodge.room, lodge.room === 409 ? { error: "room_refused" } : {});
      const post = {
        id: 3,
        parent_id: body.parent_id,
        created_at: 1700000200,
        author: "owner",
        source: "lodge",
        text: body.text,
        mode: body.mode,
        queued: body.mode === "quiet" ? 0 : 1,
      };
      lodge.posts.push(post);
      return answer(200, { post });
    }
    if (lodge.room !== 200) return answer(lodge.room, {});
    return answer(200, { posts: lodge.posts, members: members(team) });
  }
  throw new Error(`unexpected ${url}`);
};

const { createRoot } = await import("react-dom/client");
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { LodgeTeamsBody } = await vite.ssrLoadModule("/src/LodgeTeams.tsx");
await vite.close();

async function mount(t) {
  const host = document.createElement("div");
  document.body.append(host);
  const root = createRoot(host);
  await act(async () =>
    root.render(React.createElement(LodgeTeamsBody, { wolts: [...WOLTS, { wolt: "newborn" }, { wolt: "sleepy" }] })),
  );
  await flush();
  t.after(async () => {
    await act(async () => root.unmount());
    host.remove();
    reset();
  });
  return host;
}
async function click(el) {
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  await flush();
}
async function type(el, value) {
  const set = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value").set;
  await act(async () => {
    set.call(el, value);
    el.dispatchEvent(new dom.window.Event("input", { bubbles: true }));
  });
}
async function flush() {
  await act(async () => await new Promise((r) => setTimeout(r)));
}
const button = (host, words) => [...host.querySelectorAll("button")].find((b) => b.textContent.trim() === words);
// a line of a list: its title, then what is under it
const row = (host, title) => [...host.querySelectorAll("button")].find((b) => b.textContent.startsWith(title));
const within = (host, legend) =>
  [...host.querySelectorAll("section")].find((s) => s.firstElementChild.textContent.startsWith(legend));

test("the lodge's teams, each with who is on it", async (t) => {
  const host = await mount(t);
  assert.match(host.textContent, /Builders/);
  assert.match(host.textContent, /1 team in the lodge/);
  assert.match(row(host, "Builders").textContent, /2 wolts · lead astre/);
  assert.deepEqual(
    [...row(host, "Builders").querySelectorAll("img")].length,
    2, // a face for each member
  );
});

test("a lodge with teams off says so, and one that refuses says who may", async (t) => {
  lodge.directory = 404;
  assert.match((await mount(t)).textContent, /Teams are off in this lodge/);
  lodge.directory = 403;
  assert.match((await mount(t)).textContent, /only for the lodge's owner/);
});

test("a new team: a name, a lead, its members, and then its room", async (t) => {
  const host = await mount(t);
  await click(button(host, "New team"));
  assert.equal(button(host, "Create team").disabled, true); // no name and no lead yet
  await type(host.querySelector('input[aria-label="Team name"]'), "  Writers ");
  await click(row(host, "becky")); // the first one added leads
  await click(row(host, "softie"));
  assert.deepEqual(
    [...within(host, "On the team").querySelectorAll('[aria-pressed="true"]')].map(
      (b) => b.parentElement.parentElement.parentElement.textContent,
    ),
    ["beckyLead"],
  );
  assert.match(within(host, "Add wolts").textContent, /1 to pick from.*astre/s);
  await click(button(host, "Create team"));
  assert.deepEqual(lodge.saved, [{ name: "Writers", lead: 2, members: [2, 3] }]);
  assert.equal(host.querySelector('[role="tab"][aria-selected="true"]').textContent, "Room");
  assert.ok(host.querySelector('textarea[aria-label="Message Writers"]'));
});

test("a team's settings: what the lodge has, changed in one save; a refusal says so", async (t) => {
  const host = await mount(t);
  await click(row(host, "Builders"));
  await click(host.querySelector('[role="tab"][data-key="settings"]'));
  assert.equal(host.querySelector('input[aria-label="Team name"]').value, "Builders");
  assert.match(within(host, "On the team").textContent, /astre.*softie/s);
  assert.match(within(host, "Add wolts").textContent, /becky/);
  await click(row(within(host, "Add wolts"), "becky"));
  await click(host.querySelector('button[aria-label="Remove astre"]')); // the lead leaves: the next member leads
  await click(button(host, "Save team"));
  assert.deepEqual(lodge.saved, [{ team_id: 7, name: "Builders", lead: 3, members: [3, 2] }]);
  await click(
    [...within(host, "On the team").querySelectorAll("button")].filter((b) => b.textContent.trim() === "Lead")[0],
  ); // becky's
  await click(button(host, "Save team"));
  assert.equal(lodge.saved[1].lead, 2);
  lodge.saved.length = 1;
  assert.match(host.textContent, /Saved\./);
  await type(host.querySelector('input[aria-label="Team name"]'), "refuse me");
  await click(button(host, "Save team"));
  assert.match(host.textContent, /Change refused/);
});

test("a room: posts with their replies, and a post that wakes the lead unless you choose", async (t) => {
  const host = await mount(t);
  await click(row(host, "Builders"));
  const posts = host.querySelector('ol[aria-label="Room posts"]');
  assert.equal(posts.children.length, 1); // the answer sits under the post it answers
  assert.match(posts.textContent, /first.*Report to team lead · Received by astre.*an answer.*Posted quietly/s);
  assert.equal(button(host, "Send").disabled, true);
  await type(host.querySelector("textarea"), "hello team");
  assert.match(host.textContent, /Goes to the active lead · astre/);
  await click(button(host, "Send"));
  assert.equal(lodge.posted.length, 1);
  const { submission_id, ...sent } = lodge.posted[0];
  assert.match(submission_id, /^[0-9a-f]{32}$/);
  assert.deepEqual(sent, { team_id: 7, text: "hello team", mode: "lead", parent_id: null, selected: [] });
  assert.match(host.querySelector('[role="status"]').textContent, /Report to team lead · Queued for 1 member/);
  assert.equal(host.querySelector("textarea").value, "");
});

test("a reply to chosen members says which post and which mailboxes", async (t) => {
  const host = await mount(t);
  await click(row(host, "Builders"));
  await click(button(host, "Reply")); // the first post's
  await type(host.querySelector("textarea"), "to softie only");
  await click(button(host, "Selected"));
  assert.equal(button(host, "Send").disabled, true); // nobody chosen yet
  await click(button(host.querySelector("fieldset + fieldset"), "softie"));
  await click(button(host, "Send"));
  const { submission_id: _id, ...sent } = lodge.posted[0];
  assert.deepEqual(sent, { team_id: 7, text: "to softie only", mode: "selected", parent_id: 1, selected: [3] });
});

test("a post with no answer is sent again as the same post; a refused one is given back", async (t) => {
  const host = await mount(t);
  await click(row(host, "Builders"));
  await type(host.querySelector("textarea"), "did this arrive?");
  lodge.room = 500;
  await click(button(host, "Send"));
  assert.match(host.textContent, /Post status unknown/);
  assert.equal(host.querySelector("textarea").readOnly, true);
  lodge.room = 200;
  await click(button(host, "Retry same post"));
  assert.equal(lodge.posted.length, 2);
  assert.equal(lodge.posted[1].submission_id, lodge.posted[0].submission_id);
  assert.equal(host.querySelector("textarea").readOnly, false);
  await type(host.querySelector("textarea"), "refused");
  lodge.room = 409;
  await click(button(host, "Send"));
  assert.match(host.textContent, /Post refused/);
  assert.equal(host.querySelector("textarea").value, "refused"); // the draft stays, free to change
  assert.equal(host.querySelector("textarea").readOnly, false);
});

test("a room the lodge keeps for its owner shows who is on the team and nothing else", async (t) => {
  lodge.room = 403;
  const host = await mount(t);
  await click(row(host, "Builders"));
  assert.match(host.textContent, /only for the lodge's owner/);
  assert.match(host.textContent, /astre.*Lead.*softie.*Member/s);
  assert.equal(host.querySelector("textarea"), null);
});

test("many wolts: a few letters find one, and the ones with no inbox are counted, not offered", async (t) => {
  for (let i = 4; i < 12; i++) WOLTS.push({ mailbox_id: i, wolt: `extra${i}` });
  t.after(() => WOLTS.splice(3));
  const host = await mount(t);
  await click(button(host, "New team"));
  const add = within(host, "Add wolts");
  assert.match(add.textContent, /2 more wolts have no inbox yet/);
  assert.equal(row(add, "newborn"), undefined);
  await type(host.querySelector('input[aria-label="Find a wolt"]'), "sft");
  assert.deepEqual(
    [...add.querySelectorAll("button")].map((b) => b.textContent),
    ["softie"],
  );
  await type(host.querySelector('input[aria-label="Find a wolt"]'), "zzz");
  assert.match(add.textContent, /No wolt matches "zzz"/);
});
