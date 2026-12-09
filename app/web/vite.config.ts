import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The API and the UI are one process in production; in dev the proxy keeps the
// same-origin cookie working without CORS.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8765", changeOrigin: false } },
  },
  // No source maps (todo item 4, 2026-12-09): center served the whole frontend's source at
  // `/assets/index-*.js.map` to anyone who asked.
  build: { outDir: "dist", sourcemap: false },
});
