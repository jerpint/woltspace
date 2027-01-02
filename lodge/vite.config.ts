import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The page tests each start Vite at the same moment, and load modules on the server side only. The browser's dependency
// cache does nothing for them, and they share its one folder: two files replacing it at once crashed one of them.
const noCacheInTests: Plugin = {
  name: "no-dependency-cache-in-tests",
  enforce: "post", // after the plugins that ask for something in it
  apply: () => Boolean(process.env.NODE_TEST_CONTEXT), // set by `node --test`
  config(c) {
    c.optimizeDeps = { noDiscovery: true };
  },
};

// Built into the bundled connector's folder, which serves it. A lodge never builds anything.
// `npm run dev` talks to a dev room (room.py serve --dev) on ROOM, default port 4090.
const room = process.env.ROOM || "http://127.0.0.1:4090";
export default defineConfig({
  plugins: [react(), tailwindcss(), noCacheInTests],
  build: { outDir: "../container/connectors/phone/dist", emptyOutDir: true },
  server: {
    proxy: Object.fromEntries(
      [
        "/api",
        "/voice",
        "/files",
        "/join",
        "/sw.js",
        "/manifest.webmanifest",
        "/icon-180.png",
        "/icon-192.png",
        "/icon-512.png",
        "/room-icon.png",
      ].map((p) => [p, room]),
    ),
  },
});
