// The queue of what the room doesn't have yet: what counts as "wait", the order it goes in, and how a waiting item
// is shown after a reload.
import assert from "node:assert/strict";
import { createServer } from "vite";
globalThis.location ??= new URL("http://native-phone.localhost/");
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
try {
  const { verdict, flush, waitingMsg, localFiles, whole } = await vite.ssrLoadModule("/src/outbox.ts");

  assert.equal(verdict(null), "wait", "never arrived: no connection");
  assert.equal(verdict({ ok: true, status: 200 }), "sent");
  // what stands in front of the room saying it can't be reached, or is too busy: it goes again by itself
  for (const status of [408, 429, 502, 503, 504, 520, 522, 530])
    assert.equal(verdict({ ok: false, status }), "wait", `${status}`);
  // the room itself said no, or broke on it: sending the same thing again by itself would only repeat that
  for (const status of [400, 403, 404, 409, 413, 500, 501])
    assert.equal(verdict({ ok: false, status }), "refused", `${status}`);

  // oldest first, one at a time, and it stops at the first that has to wait
  const tried = [];
  let running = 0;
  const answers = { a: "sent", b: "refused", c: "wait", d: "sent" };
  const sendOne = async (cid) => {
    assert.equal(++running, 1, "never two at once");
    tried.push(cid);
    await new Promise((ok) => setTimeout(ok, 5));
    running--;
    return answers[cid];
  };
  assert.deepEqual(await flush(["a", "b", "c", "d"], sendOne), ["sent", "refused", "wait"]);
  assert.deepEqual(tried, ["a", "b", "c"], "nothing after the one that waits is tried");

  // a second run while one is going does nothing; afterwards it runs again
  const slow = flush(["a"], sendOne);
  assert.deepEqual(await flush(["d"], sendOne), [], "a run in progress is not doubled");
  assert.deepEqual(await slow, ["sent"]);
  assert.deepEqual(await flush(["d"], sendOne), ["sent"], "free again once the first is done");
  // a send that throws counts as waiting, and does not leave the queue stuck
  assert.deepEqual(
    await flush(["a", "d"], async () => {
      throw new Error("boom");
    }),
    ["wait"],
  );
  assert.deepEqual(await flush(["d"], sendOne), ["sent"], "not stuck after a throw");

  const url = () => "blob:local";
  const typed = waitingMsg({ cid: "t1", owner: "me@x", text: "an idea", thread: "c1", at: 10 }, 5.9, url);
  assert.deepEqual(
    {
      id: typed.id,
      cid: typed.cid,
      text: typed.text,
      thread: typed.thread,
      failed: typed.failed,
      queued: typed.queued,
    },
    { id: "t1", cid: "t1", text: "an idea", thread: "c1", failed: true, queued: true },
  );
  assert.equal(typed.email, "me@x");
  assert.equal(typed.to, undefined, "a reply in a chat names no one");

  const first = waitingMsg(
    { cid: "t2", owner: "me@x", text: "hi", title: "Plans", who: { softie: "in", astre: "paused" }, at: 11 },
    5.9,
    url,
  );
  assert.deepEqual(first.to, ["softie"], "a new chat's first message shows who it goes to, not who is paused");
  assert.equal(first.title, "Plans");

  const shot = new File(["x".repeat(12)], "Screenshot 1.PNG", { type: "image/png" });
  const noExt = new File(["x"], "notes", { type: "text/plain" });
  assert.deepEqual(localFiles([shot, noExt], url), [
    { name: "Screenshot 1.PNG", type: "png", size: 12, url: "blob:local" },
    { name: "notes", type: "plain", size: 1, url: "blob:local" },
  ]);
  const files = waitingMsg({ cid: "f1", owner: "me@x", files: [shot], text: "look", wolt: "softie", at: 12 }, 5.9, url);
  assert.equal(files.files.length, 1);
  assert.equal(files.files[0].type, "png");
  assert.equal(files.text, "look");
  assert.deepEqual(files.to, ["softie"]);
  assert.equal(files.audio, undefined);

  const note = waitingMsg(
    {
      cid: "v1",
      owner: "me@x",
      blob: new Blob(["a"]),
      type: "audio/mp4",
      seconds: 3,
      group: ["softie", "astre"],
      at: 9,
    },
    5.9,
    url,
  );
  assert.equal(note.audio, "local");
  assert.equal(note.localUrl, "blob:local");
  assert.equal(note.seconds, 3);
  assert.equal(note.text, "");
  assert.deepEqual(note.to, ["softie", "astre"]);
  // what the room refused comes back too, but as "didn't send": it does not go again by itself
  const no = waitingMsg({ cid: "t9", owner: "me@x", text: "too long", thread: "c1", at: 13, refused: true }, 5.9, url);
  assert.equal(no.failed, true);
  assert.equal(no.queued, false);
  // storage that hands back something broken (seen with stores that can't keep files): not shown, not sent
  assert.equal(whole({ cid: "f1", owner: "me@x", files: [shot], text: "", at: 1 }), true);
  assert.equal(whole({ cid: "f2", owner: "me@x", files: [{}], text: "", at: 1 }), false);
  assert.equal(whole({ cid: "f3", owner: "me@x", files: [], text: "", at: 1 }), false);
  assert.equal(whole({ cid: "t3", owner: "me@x", text: "hi", at: 1 }), true);
  console.log("Outbox: what waits, in what order it goes, how it shows after a reload");
} finally {
  await vite.close();
}
