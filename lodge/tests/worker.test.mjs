// The push worker, as the lodge serves it: only a window showing the Lodge itself counts as the Lodge.
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const at = fileURLToPath(new URL("../../container/connectors/phone/sw.js", import.meta.url));

function worker(windows) {
  const on = {},
    shown = [],
    opened = [],
    focused = [];
  const self = {
    addEventListener: (name, fn) => {
      on[name] = fn;
    },
    skipWaiting() {},
    registration: {
      scope: "https://lodge.example/",
      showNotification: async (title) => {
        shown.push(title);
      },
    },
    clients: {
      claim: async () => {},
      matchAll: async () =>
        windows.map((w) => ({
          ...w,
          postMessage() {},
          focus: async () => {
            focused.push(w.url);
          },
        })),
      openWindow: async (url) => {
        opened.push(url);
      },
    },
  };
  vm.runInNewContext(readFileSync(at, "utf8"), { self, URL, URLSearchParams });
  const fire = async (name, event) => {
    let wait;
    on[name]({
      ...event,
      waitUntil: (p) => {
        wait = p;
      },
    });
    await wait;
  };
  return { fire, shown, opened, focused };
}
const push = { data: { json: () => ({ title: "softie", body: "hi", id: "m1", thread: "t1" }) } };
const click = { notification: { close() {}, data: { id: "m1", thread: "t1" } } };

test("the push worker", { skip: !existsSync(at) && "the lodge's connector is not beside this folder" }, async (t) => {
  await t.test("another page on the same address does not hush a notification", async () => {
    const w = worker([
      { url: "https://lodge.example/wolt/softie/site/", visibilityState: "visible" },
      { url: "https://lodge.example/classic", visibilityState: "visible" },
    ]);
    await w.fire("push", push);
    assert.deepEqual(w.shown, ["softie"]);
  });
  await t.test("a visible Lodge does", async () => {
    const w = worker([{ url: "https://lodge.example/#m=1", visibilityState: "visible" }]);
    await w.fire("push", push);
    assert.deepEqual(w.shown, []);
  });
  await t.test("a tap opens the Lodge, not whatever page is open", async () => {
    const w = worker([{ url: "https://lodge.example/app/notes/", visibilityState: "visible" }]);
    await w.fire("notificationclick", click);
    assert.deepEqual(w.focused, []);
    assert.deepEqual(w.opened, ["https://lodge.example/#m=m1&t=t1"]);
  });
  await t.test("a tap goes to an open Lodge", async () => {
    const w = worker([
      { url: "https://lodge.example/classic", visibilityState: "visible" },
      { url: "https://lodge.example/", visibilityState: "hidden" },
    ]);
    await w.fire("notificationclick", click);
    assert.deepEqual(w.focused, ["https://lodge.example/"]);
    assert.deepEqual(w.opened, []);
  });
});

test("a Shellphone push opens the Lodge with a room and thread", { skip: !existsSync(at) }, async () => {
  const w = worker([]);
  const id = "a".repeat(32);
  await w.fire("notificationclick", {
    notification: { close() {}, data: { id, shellphone: true, thread: id, room: "https://example.invalid" } },
  });
  assert.deepEqual(w.opened, ["https://lodge.example/?shellphone=" + id + "&thread=" + id]);
});
