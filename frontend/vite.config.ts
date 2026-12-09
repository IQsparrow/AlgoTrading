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
      "/api": { target: api, changeOrigin: true },
      "/health": { target: api, changeOrigin: true },
    },
  },
});
