import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 开发时把 /api 与 /ws 代理到本地后端 (默认 8177)
const BACKEND = process.env.LF_BACKEND || "http://localhost:8177";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": BACKEND,
      "/ws": { target: BACKEND, ws: true },
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
