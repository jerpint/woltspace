import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Built beside the live files, then swapped in (swap.mjs): a failed build never breaks the running app.
export default defineConfig({
  build: { outDir: "../dist.new", emptyOutDir: true, chunkSizeWarningLimit: 2000 },
  plugins: [react()],
});
