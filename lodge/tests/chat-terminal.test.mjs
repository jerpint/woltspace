import assert from "node:assert/strict";
import { createServer } from "vite";
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
try {
  const { chatTerminal, groupSeat, seatTerminal } = await vite.ssrLoadModule("/src/chatTerminal.ts");
  // a group: each wolt's own running session in that chat, never another chat's, another wolt's or a stopped one
  const row = (wolt, name, status, groups) => ({ wolt, name, status, groups });
  const rows = [
    row("nell", "nell-old", "stopped", ["g1"]),
    row("nell", "nell-else", "running", ["g2"]),
    row("pip", "pip-x", "running", ["g1"]),
    row("nell", "nell-here", "running", ["g1"]),
  ];
  assert.equal(groupSeat(rows, "g1", "nell").name, "nell-here");
  assert.equal(groupSeat(rows, "g2", "pip"), undefined);
  assert.deepEqual(seatTerminal(rows[3], "https://lodge.example"), {
    link: "https://lodge.example/tui?session=nell-here&view=terminal",
    frame: "https://lodge.example/tui?session=nell-here&view=terminal",
  });
  const m = (wolt, session, terminal) => ({ wolt, meta: session ? { session } : {}, terminal });
  const old = "https://lodge.example/tui?session=old",
    current = "https://lodge.example/tui?session=new";
  assert.equal(chatTerminal([m("astre", "old", old), m("astre", "new", current)], "astre"), current);
  assert.equal(
    chatTerminal([m("astre", "old", old), m("astre", "new", undefined)], "astre"),
    undefined,
    "never link old session after selection changes",
  );
  assert.equal(chatTerminal([m("softie", "new", current)], "astre"), undefined, "never borrow another wolt terminal");
  assert.equal(chatTerminal([m("astre", "new", "javascript:alert(1)")], "astre"), undefined);
  assert.equal(
    chatTerminal([m("astre", "new", "https://lodge.example/tui")], "astre"),
    undefined,
    "missing session fails closed",
  );
  // a lodge on this computer with no public address: the page links the chat's current session itself
  const here = "http://native-phone.localhost:47811/?stream",
    s1 = "astre-sly-pond-1a2b3c";
  assert.equal(
    chatTerminal([m("astre", s1, undefined)], "astre", here),
    "http://localhost:47811/tui?session=astre-sly-pond-1a2b3c",
  );
  assert.equal(
    chatTerminal([m("astre", s1, undefined)], "astre", "http://native-phone.localhost/"),
    "http://localhost/tui?session=astre-sly-pond-1a2b3c",
  );
  assert.equal(chatTerminal([m("astre", "new", current)], "astre", here), current, "a real https link still wins");
  assert.equal(
    chatTerminal([m("astre", "softie-x-1", undefined)], "astre", here),
    undefined,
    "never another wolt session",
  );
  assert.equal(chatTerminal([m("astre", undefined, undefined)], "astre", here), undefined, "no session, no link");
  assert.equal(
    chatTerminal([m("astre", s1, undefined)], "astre", "http://native-phone.lodge.example/"),
    undefined,
    "plain http off this computer: no link",
  );
  assert.equal(
    chatTerminal([m("astre", s1, undefined)], "astre", "https://native-phone.lodge.example/"),
    undefined,
    "a public lodge sends its own links",
  );
  assert.equal(chatTerminal([m("astre", s1, undefined)], "astre", "http://evil.localhost.example/"), undefined);
  assert.equal(
    chatTerminal([m("astre", s1, undefined)], "astre", "http://127.0.0.1:4493/"),
    undefined,
    "lodge address unknown there",
  );
  console.log("Chat terminal selection, switched-session fence and invalid URLs pass");
} finally {
  await vite.close();
}
