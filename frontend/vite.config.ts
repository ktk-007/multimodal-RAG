import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API serves user files under /assets, so the UI's own bundles go to /static.
export default defineConfig({
  plugins: [react()],
  build: { assetsDir: "static", outDir: "dist" },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/assets": "http://localhost:8000",
      "/widget.js": "http://localhost:8000",
    },
  },
});
