import { defineConfig } from "vite";

// dev時はフロント(:5173)からサーバー(:8000)へプロキシし、本番はFastAPIが dist を同一オリジン配信する。
// これにより api.ts は常に相対パスでよく、CORS差を気にしなくて済む。
const API_TARGET = "http://localhost:8000";

export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/health": API_TARGET,
      "/reconstruct": API_TARGET,
      "/export": API_TARGET,
      "/calibrate": API_TARGET,
      "/api": API_TARGET,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
