import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

/** Every browser that runs this app reads woff2, so don't ship the .woff copy of each font. */
const woff2Only: Plugin = {
  name: "woff2-only",
  enforce: "pre",
  transform: (code, id) => id.includes("@fontsource") && id.endsWith(".css")
    ? code.replace(/,\s*url\([^)]*\.woff\)\s*format\(['"]woff['"]\)/g, "") : null,
};

// Dev: run the Python server on :8000, then `npm run dev` here (proxies /api and /ws).
export default defineConfig({
  plugins: [woff2Only, react()],
  build: {
    // the map engine changes far less often than the app: its own file stays cached across releases
    rollupOptions: { output: { manualChunks: { maplibre: ["maplibre-gl"] } } },
    // The home page does not draw a map. Preloading the map engine makes every guest download it
    // before they join, which is the burst most likely to crowd a shared tunnel.
    modulePreload: { resolveDependencies: (_url, deps) => deps.filter((dep) => !dep.includes("maplibre")) },
    chunkSizeWarningLimit: 900,
  },
  server: {
    host: true,
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});
