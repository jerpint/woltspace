// dist/faces.json: the wolts' pixels and hats, from the page's own files. The lodge's server reads it to dress the
// wolt button in an app (server/app.py), which is drawn before any chat is open. Run by `npm run build`.
import { writeFileSync } from "node:fs";
import { createServer } from "vite";

const vite = await createServer({ server: { middlewareMode: true, hmr: false, watch: null }, appType: "custom" });
const { SPRITES, HAT_AT } = await vite.ssrLoadModule("/src/sprites.ts");
const { HATS, hatSrc } = await vite.ssrLoadModule("/src/hats.ts");
const hats = HATS.map(({ id, w, h }) => ({ id, w, h, src: hatSrc(id) }));
if (hats.some((h) => !h.src?.startsWith("data:image/png;base64,"))) throw new Error("a hat has no picture");
const out = new URL("../../container/connectors/phone/dist/faces.json", import.meta.url);
writeFileSync(out, JSON.stringify({ sprites: SPRITES, at: HAT_AT, hats }));
await vite.close();
