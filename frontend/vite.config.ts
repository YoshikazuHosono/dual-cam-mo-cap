import { defineConfig } from "vite";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// dev時はフロント(:5173)からサーバー(:8000)へプロキシし、本番はFastAPIが dist を同一オリジン配信する。
// これにより api.ts は常に相対パスでよく、CORS差を気にしなくて済む。
const API_TARGET = "http://localhost:8000";

// バージョンは package.json を単一の真実の源とし、ビルド時に __APP_VERSION__ へ注入する。
// 出力FBXのファイル名などで参照する（src/version.ts 経由）。サーバー側 __version__ と揃えること。
const pkg = JSON.parse(
  readFileSync(fileURLToPath(new URL("./package.json", import.meta.url)), "utf-8"),
) as { version: string };

export default defineConfig({
  define: {
    __APP_VERSION__: JSON.stringify(pkg.version),
  },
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
