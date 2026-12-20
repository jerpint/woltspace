import assert from "node:assert/strict";
import { createServer } from "vite";
globalThis.location ??= new URL("http://native-phone.localhost/");
globalThis.localStorage ??= { getItem: () => null, setItem() {} };
const vite = await createServer({ server: { middlewareMode: true }, appType: "custom", logLevel: "error" });
try {
  const { starterWolt } = await vite.ssrLoadModule("/src/Welcome.tsx");
  const lodge = (wolts) => ({
    lodge: true,
    me: "me@x",
    members: { people: [], wolts },
    working: {},
    seen: {},
    tabs: [],
  });
  const onboardie = { wolt: "onboardie", owner: "me@x", creature: "beaver", origin: "starter" };
  const pal = { wolt: "pal", owner: "me@x", creature: "otter" };
  assert.equal(starterWolt(lodge([pal, onboardie]))?.wolt, "onboardie", "a new lodge greets you with its starter wolt");
  assert.equal(
    starterWolt(lodge([pal])),
    undefined,
    "no starter, no card (the lodge stops marking it once you said hi)",
  );
  assert.equal(starterWolt(lodge([{ ...onboardie, paused: true }])), undefined, "a starter switched off isn't offered");
  assert.equal(starterWolt({ ...lodge([onboardie]), lodge: false }), undefined, "a shared room is not a new lodge");
  console.log("The welcome card greets the starter wolt only");
} finally {
  await vite.close();
}
