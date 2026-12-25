// The opener's table (src/opener.ts): where each surface opens, on each layout, from each place it is asked.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { place, closeOf, layoutOf, terminalFor, readSide, withSide, SIDE_KEY } =
  await vite.ssrLoadModule("/src/opener.ts");
await vite.close();

const LAYOUTS = ["dock", "medium", "phone", "alone"];
const FROMS = ["chat", "tray", "map", "palette", "command", "card", "list"];
const T = { link: "https://lodge.example/tui?session=s1", frame: "https://lodge.example/tui?session=s1" };
const LINK_ONLY = { link: "https://lodge.example/tui?session=s1", frame: "" };

test("the layout comes from the width, and a page alone wins at any width", () => {
  assert.equal(layoutOf(390), "phone");
  assert.equal(layoutOf(899), "phone");
  assert.equal(layoutOf(900), "medium");
  assert.equal(layoutOf(1099), "medium");
  assert.equal(layoutOf(1100), "dock");
  assert.equal(layoutOf(1400, true), "alone");
  assert.equal(layoutOf(390, true), "alone");
});

test("a chat: a dock tab among the chats, the chat itself elsewhere, over the map from the map", () => {
  assert.deepEqual(place({ kind: "chat", thread: "c1" }, { layout: "dock", from: "list" }), {
    at: "tab",
    id: "chat:c1",
    beside: false,
  });
  assert.deepEqual(place({ kind: "chat", thread: "c1" }, { layout: "dock", from: "map" }), {
    at: "popup",
    thread: "c1",
  });
  assert.deepEqual(place({ kind: "chat", thread: "c1" }, { layout: "phone", from: "map" }), {
    at: "popup",
    thread: "c1",
  });
  for (const layout of ["medium", "phone"])
    for (const from of ["list", "card", "palette", "chat"])
      assert.deepEqual(
        place({ kind: "chat", thread: "c1" }, { layout, from }),
        { at: "pane", thread: "c1" },
        `${layout} ${from}`,
      );
});

test("a page: in a one-wolt chat's own side when tapped there in the dock, else a tab beside; tray or overlay elsewhere", () => {
  assert.deepEqual(place({ kind: "page", id: "p", thread: "c1" }, { layout: "dock", from: "chat", oneWolt: true }), {
    at: "side",
    thread: "c1",
    key: "p:p",
  });
  assert.deepEqual(place({ kind: "page", id: "p", thread: "g1" }, { layout: "dock", from: "chat", oneWolt: false }), {
    at: "tab",
    id: "page:p",
    beside: true,
  });
  assert.deepEqual(place({ kind: "page", id: "p" }, { layout: "dock", from: "palette" }), {
    at: "tab",
    id: "page:p",
    beside: true,
  });
  assert.deepEqual(place({ kind: "page", id: "p", thread: "c1" }, { layout: "dock", from: "map", oneWolt: true }), {
    at: "tab",
    id: "page:p",
    beside: true,
  });
  for (const layout of ["medium", "phone"]) {
    assert.deepEqual(place({ kind: "page", id: "p" }, { layout, from: "chat" }), { at: "overlay" });
    assert.deepEqual(place({ kind: "page", id: "p" }, { layout, from: "chat", trayOpen: true }), {
      at: "sheet",
      key: "p:p",
    });
    assert.deepEqual(place({ kind: "page", id: "p" }, { layout, from: "tray" }), { at: "sheet", key: "p:p" });
  }
});

test("a site: /site stays a tab of its own everywhere; the chat's side or a tab beside in the dock; the tray elsewhere", () => {
  for (const layout of ["dock", "medium", "phone"]) {
    assert.deepEqual(
      place({ kind: "site", wolt: "w", thread: "c1" }, { layout, from: "command", siteUrl: "https://l/wolt/w/site/" }),
      { at: "window", url: "https://l/wolt/w/site/" },
    );
    assert.equal(place({ kind: "site", wolt: "w", thread: "c1" }, { layout, from: "command" }).at, "none");
  }
  assert.deepEqual(place({ kind: "site", wolt: "w", thread: "c1" }, { layout: "dock", from: "tray" }), {
    at: "side",
    thread: "c1",
    key: "site",
  });
  // kept as it was: a wolt picked in the dock's chat-list search, and ⌘K, open its site as a tab
  assert.deepEqual(place({ kind: "site", wolt: "w" }, { layout: "dock", from: "list" }), {
    at: "tab",
    id: "site:w",
    beside: true,
  });
  assert.deepEqual(place({ kind: "site", wolt: "w" }, { layout: "dock", from: "palette" }), {
    at: "tab",
    id: "site:w",
    beside: true,
  });
  for (const layout of ["medium", "phone"])
    assert.deepEqual(place({ kind: "site", wolt: "w", thread: "c1" }, { layout, from: "tray" }), {
      at: "sheet",
      key: "site",
    });
});

test("a terminal: framed as the chat's face in the dock when allowed, else its own browser tab; nothing without a link", () => {
  const s = { kind: "terminal", wolt: "w", thread: "c1" };
  for (const from of ["palette", "command", "chat"])
    assert.deepEqual(place(s, { layout: "dock", from, terminal: T }), {
      at: "face",
      thread: "c1",
      url: T.frame,
      in: "tab",
    });
  assert.deepEqual(place(s, { layout: "dock", from: "map", terminal: T }), {
    at: "face",
    thread: "c1",
    url: T.frame,
    in: "popup",
  });
  assert.deepEqual(place(s, { layout: "dock", from: "command", terminal: LINK_ONLY }), {
    at: "window",
    url: LINK_ONLY.link,
  });
  // medium and phone never frame it, even when they could
  for (const layout of ["medium", "phone"])
    assert.deepEqual(place(s, { layout, from: "command", terminal: T }), { at: "overlay", url: T.frame });
  for (const layout of ["medium", "phone"])
    assert.deepEqual(place(s, { layout, from: "list", terminal: LINK_ONLY }), { at: "window", url: LINK_ONLY.link });
  for (const layout of ["dock", "medium", "phone"])
    assert.equal(place(s, { layout, from: "command", terminal: { link: "", frame: "" } }).at, "none");
});

test("the map: a dock tab, the phone's overlay, none in the medium layout", () => {
  assert.deepEqual(place({ kind: "map" }, { layout: "dock", from: "list" }), { at: "tab", id: "map", beside: false });
  assert.deepEqual(place({ kind: "map" }, { layout: "phone", from: "list" }), { at: "overlay" });
  assert.equal(place({ kind: "map" }, { layout: "medium", from: "list" }).at, "none");
});

test("a page alone opens nothing else, and every answer has one close rule", () => {
  const all = [
    { kind: "chat", thread: "c" },
    { kind: "page", id: "p" },
    { kind: "site", wolt: "w" },
    { kind: "terminal", wolt: "w", thread: "c" },
    { kind: "map" },
  ];
  for (const s of all)
    for (const from of FROMS) assert.equal(place(s, { layout: "alone", from, terminal: T }).at, "none");
  const rules = new Set();
  for (const s of all)
    for (const layout of LAYOUTS)
      for (const from of FROMS)
        for (const trayOpen of [false, true])
          for (const oneWolt of [false, true]) {
            const p = place(
              { ...s, thread: s.thread || "c" },
              { layout, from, trayOpen, oneWolt, terminal: T, siteUrl: "https://l/" },
            );
            const c = closeOf(p);
            assert.ok(typeof c === "string" && c, JSON.stringify(p));
            rules.add(p.at + ">" + c);
          }
  // one rule per place, never two
  const byPlace = new Map();
  for (const r of rules) {
    const [at, c] = r.split(">");
    assert.ok(!byPlace.has(at) || byPlace.get(at) === c, at);
    byPlace.set(at, c);
  }
  assert.equal(closeOf({ at: "sheet", key: "site" }), "put-tray-away");
  assert.equal(closeOf({ at: "side", thread: "c", key: "p:x" }), "side-default");
});

const m = (wolt, session, terminal) => ({ wolt, meta: session ? { session } : {}, terminal });

test("the one terminal rule: the current session's https link, framed only at the lodge's own address", () => {
  const old = "https://lodge.example/tui?session=old",
    cur = "https://lodge.example/tui?session=new";
  const list = [m("w", "old", old), m("w", "new", cur)];
  assert.deepEqual(terminalFor(list, "w", "https://lodge.example"), { link: cur, frame: cur });
  assert.deepEqual(terminalFor(list, "w", "https://elsewhere.example"), { link: cur, frame: "" });
  assert.deepEqual(terminalFor(list, "w", ""), { link: cur, frame: "" });
  // the chat moved to a session with no link yet: the old session's link is not offered
  assert.deepEqual(terminalFor([m("w", "old", old), m("w", "newer")], "w", "https://lodge.example"), {
    link: "",
    frame: "",
  });
  assert.deepEqual(terminalFor([m("w", "a", "http://lodge.example/tui?session=a")], "w", "https://lodge.example"), {
    link: "",
    frame: "",
  });
  assert.deepEqual(terminalFor([m("w", "a", "not a url")], "w", "not a url"), { link: "", frame: "" });
  assert.deepEqual(terminalFor([], "w", "https://lodge.example"), { link: "", frame: "" });
});

const store = (o) => (k) => (k in o ? o[k] : null);

test("side memory: one shape, reading the keys it replaces", () => {
  const got = readSide(
    store({
      "lodge-dock-side-at": JSON.stringify({ c1: "p:a", c2: "site" }),
      "lodge-dock-side-off": JSON.stringify({ c1: ["x", "y"] }),
      "lodge-tray-off": JSON.stringify({ c1: ["y", "z"], c3: ["q"] }),
    }),
  );
  assert.deepEqual(got, { c1: { at: "p:a", off: ["x", "y", "z"] }, c2: { at: "site" }, c3: { off: ["q"] } });
});

test("side memory: once written, the new key is the whole memory, so a page put back stays back", () => {
  const old = {
    "lodge-dock-side-at": JSON.stringify({ c1: "p:a", c2: "site" }),
    "lodge-tray-off": JSON.stringify({ c1: ["x"] }),
  };
  assert.deepEqual(readSide(store({ ...old, [SIDE_KEY]: JSON.stringify({ c1: { at: "site", off: ["w"] } }) })), {
    c1: { at: "site", off: ["w"] },
  });
  // the first write carries what the old keys held: read, changed, written, read again
  const first = withSide(readSide(store(old)), "c1", { off: [] });
  assert.deepEqual(readSide(store({ ...old, [SIDE_KEY]: JSON.stringify(first) })), {
    c1: { at: "p:a" },
    c2: { at: "site" },
  }); // x, put back, stays back
});

test("side memory: anything malformed is ignored, never thrown", () => {
  assert.deepEqual(readSide(store({})), {});
  assert.deepEqual(
    readSide(store({ "lodge-dock-side-at": "{bad", "lodge-tray-off": "[1,2]", [SIDE_KEY]: "null" })),
    {},
  );
  assert.deepEqual(
    readSide(
      store({
        "lodge-tray-off": JSON.stringify({ c1: [1, "a", null] }),
        [SIDE_KEY]: JSON.stringify({ c2: "site", c3: { at: 5 } }),
      }),
    ),
    { c2: {}, c3: {} },
  );
  assert.deepEqual(readSide(store({ "lodge-tray-off": JSON.stringify({ c1: [1, "a", null] }), [SIDE_KEY]: "[]" })), {
    c1: { off: ["a"] },
  });
  assert.deepEqual(
    readSide(() => {
      throw new Error("no storage");
    }).constructor,
    Object,
  );
});

test("side memory: one chat changed, the others kept, the pages off list bounded", () => {
  const all = { c1: { at: "site" }, c2: { at: "p:a", off: ["a"] } };
  assert.deepEqual(withSide(all, "c1", { at: "p:b" }), { c1: { at: "p:b" }, c2: { at: "p:a", off: ["a"] } });
  assert.deepEqual(all.c1, { at: "site" }); // not changed in place
  const many = Array.from({ length: 250 }, (_, i) => "p" + i);
  assert.equal(withSide({}, "c", { off: many }).c.off.length, 200);
  assert.equal(withSide({}, "c", { off: many }).c.off.at(-1), "p249");
});

test("at the lodge's own page the terminal is framed from this address, alone, whatever address the link has", () => {
  const here = "http://localhost:7777";
  const framed = "http://localhost:7777/tui?session=w-new&view=terminal";
  // a link written with the lodge's public address: the link stays, the frame is this address
  const pub = "https://lodge.example/tui?session=w-new";
  assert.deepEqual(terminalFor([m("w", "w-new", pub)], "w", "", here), { link: pub, frame: framed });
  // no public address, so no link from the lodge: the session the chat talks to now, if it is this wolt's
  assert.deepEqual(terminalFor([m("w", "w-new")], "w", "", here), {
    link: "http://localhost:7777/tui?session=w-new",
    frame: framed,
  });
  assert.deepEqual(terminalFor([m("w", "other-new")], "w", "", here), { link: "", frame: "" });
  assert.deepEqual(terminalFor([], "w", "", here), { link: "", frame: "" });
  assert.deepEqual(terminalFor([m("w", "w-new", pub)], "w", "", "not a url"), { link: pub, frame: "" });
  // not the lodge's own page: as before, nothing framed
  assert.deepEqual(terminalFor([m("w", "w-new", pub)], "w", "", ""), { link: pub, frame: "" });
});

test("state.sessions (now) wins when messages still name an older dead session", () => {
  const here = "http://localhost:7777";
  const oldPub = "https://lodge.example/tui?session=w-old";
  const newPub = "https://lodge.example/tui?session=w-new";
  // messages name w-old (no switch line in this sibling chat), state.sessions names w-new: w-new opens
  assert.deepEqual(terminalFor([m("w", "w-old", oldPub)], "w", "", here, "w-new"), {
    link: "http://localhost:7777/tui?session=w-new",
    frame: "http://localhost:7777/tui?session=w-new&view=terminal",
  });
  // outside the lodge's own page, the stale w-old link is refused until w-new has a link of its own
  assert.deepEqual(terminalFor([m("w", "w-old", oldPub)], "w", "https://lodge.example", "", "w-new"), {
    link: "",
    frame: "",
  });
  assert.deepEqual(
    terminalFor([m("w", "w-old", oldPub), m("w", "w-new", newPub)], "w", "https://lodge.example", "", "w-new"),
    { link: newPub, frame: newPub },
  );
  // another wolt's session name is ignored
  assert.deepEqual(terminalFor([], "w", "", here, "other-new"), { link: "", frame: "" });
});
