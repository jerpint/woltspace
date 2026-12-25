// The bars of a voice note that came without them (src/voicePeaks.ts): measured from the sound, once, and kept.
import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";

const store = new Map();
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
let decoded = 0;
let samples = new Float32Array(0);
globalThis.window = {
  OfflineAudioContext: class {
    async decodeAudioData() {
      decoded++;
      return { getChannelData: () => samples };
    }
  },
};
let served = true;
globalThis.fetch = async () => ({ ok: served, arrayBuffer: async () => new ArrayBuffer(8) });

const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
const { peaksOf, measurePeaks } = await vite.ssrLoadModule("/src/voicePeaks.ts");
await vite.close();

test("each bar is how loud its slice is, and silence stays flat", () => {
  const s = new Float32Array(64); // two samples a bar
  s[0] = s[1] = 0.1; // bar 0: 0.1 × 3 × 99
  s[2] = 0.2; // bar 1: the slice's energy, with the sign of the swing left out
  s[3] = -0.2;
  s[4] = s[5] = 0.9; // bar 2: past the top stays at the top
  s[6] = 0.2; // bar 3: half of it silent, so lower than bar 1
  const peaks = peaksOf(s);
  assert.equal(peaks.length, 32);
  assert.deepEqual(peaks.slice(0, 5), [30, 59, 99, 42, 0]);
  assert.ok(
    peaksOf(new Float32Array(1000)).every((v) => v === 0),
    "silence stays flat",
  );
  assert.equal(peaksOf(new Float32Array(0)), undefined);
  assert.equal(peaksOf(new Float32Array(5).fill(0.25)).length, 32, "a note shorter than its bars still has them all");
});

test("a note is listened to once, and what was measured is kept on the device", async () => {
  samples = new Float32Array(3200).fill(0.2);
  const first = await measurePeaks("/voice/a.ogg");
  assert.equal(first.length, 32);
  assert.equal(first[0], 59);
  assert.equal(decoded, 1);
  assert.deepEqual(await measurePeaks("/voice/a.ogg"), first);
  assert.equal(decoded, 1, "asked again in the same page: not listened to again");
  assert.deepEqual(JSON.parse(store.get("lodge.voice.peaks./voice/a.ogg")), first);
  store.set("lodge.voice.peaks./voice/b.ogg", JSON.stringify([1, 2, 3]));
  assert.deepEqual(await measurePeaks("/voice/b.ogg"), [1, 2, 3]);
  assert.equal(decoded, 1, "kept from an earlier visit: not listened to at all");
});

test("a note that cannot be fetched or read keeps its flat line", async () => {
  served = false;
  assert.equal(await measurePeaks("/voice/gone.ogg"), undefined);
  served = true;
  window.OfflineAudioContext = class {
    async decodeAudioData() {
      throw new Error("unknown format");
    }
  };
  assert.equal(await measurePeaks("/voice/odd.ogg"), undefined);
  store.set("lodge.voice.peaks./voice/bad.ogg", "{not json");
  delete window.OfflineAudioContext;
  assert.equal(await measurePeaks("/voice/bad.ogg"), undefined, "no way to listen here, and nothing usable kept");
});
