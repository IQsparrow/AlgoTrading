/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API address: the compose service by default; set API_PROXY (e.g. http://localhost:8000) to run Vite outside Docker.
const api = process.env.API_PROXY ?? "http://backend:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      // Keeps the page's own Host, which the server compares with the Origin. It must stand before "/api".
      "/api/v1/orderflow/ws": { target: api, ws: true },
      "/api/v1/india-orderflow/ws": { target: api, ws: true },
      "/api": { target: api, changeOrigin: true },
      "/health": { target: api, changeOrigin: true },
    },
  },
  test: {
    // Node 25+ ships a global localStorage that shadows jsdom's; this puts a working one back.
    setupFiles: ["./src/test/setupStorage.ts"],
  },
});
