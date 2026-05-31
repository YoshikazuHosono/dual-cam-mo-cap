/**
 * MediaPipe の WASM 一式とモデルを public/ へ同梱する（完全オフライン運用のため）。
 *
 * なぜ: 既定の MediaPipe は WASM を jsDelivr、モデルを Google Storage から取得するので
 * ネット必須になる。本プロジェクトは「セルフホストでローカル完結」が方針なので、
 * 配布物をローカルに置いてフロントからローカルパスで読む。
 *
 * - WASM: node_modules の @mediapipe/tasks-vision/wasm をコピー（ネット不要）。
 * - モデル: 初回のみ公式配布物をダウンロード（要ネット。2回目以降はキャッシュ）。
 *
 * `npm run build` の prebuild で自動実行される（手動ビルドでも漏れないように）。
 * モデルDLに失敗してもビルドは止めない（WASMは入る・モデルは後から置ける）。warn だけ出す。
 */
import { cpSync, existsSync, mkdirSync, statSync, createWriteStream } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { Readable } from "node:stream";

const HERE = dirname(fileURLToPath(import.meta.url));
const FRONTEND = dirname(HERE);
const WASM_SRC = join(FRONTEND, "node_modules", "@mediapipe", "tasks-vision", "wasm");
const WASM_DST = join(FRONTEND, "public", "mediapipe", "wasm");
const MODEL_DIR = join(FRONTEND, "public", "mediapipe", "models");
const MODEL_DST = join(MODEL_DIR, "pose_landmarker_lite.task");

// 公式の Pose Landmarker（lite, float16。現行アプリが使っているモデルに合わせる）。
// pose.ts の参照ファイル名と一致させること。
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

function copyWasm() {
  if (!existsSync(WASM_SRC)) {
    console.warn(
      `⚠ WASM 元が見つかりません: ${WASM_SRC}\n  先に \`npm install\` を実行してね。`,
    );
    return;
  }
  mkdirSync(WASM_DST, { recursive: true });
  cpSync(WASM_SRC, WASM_DST, { recursive: true });
  console.log(`· WASM を同梱: ${WASM_DST}`);
}

async function downloadModel() {
  if (existsSync(MODEL_DST) && statSync(MODEL_DST).size > 0) {
    console.log(`· モデルは既に同梱済み（スキップ）: ${MODEL_DST}`);
    return;
  }
  mkdirSync(MODEL_DIR, { recursive: true });
  console.log(`· モデルをダウンロード: ${MODEL_URL}`);
  try {
    const res = await fetch(MODEL_URL);
    if (!res.ok || !res.body) {
      throw new Error(`HTTP ${res.status}`);
    }
    await new Promise((resolve, reject) => {
      const out = createWriteStream(MODEL_DST);
      Readable.fromWeb(res.body).pipe(out);
      out.on("finish", resolve);
      out.on("error", reject);
    });
    console.log(`· モデル同梱 完了: ${MODEL_DST}`);
  } catch (err) {
    console.warn(
      `⚠ モデルのダウンロードに失敗しました（${String(err)}）。\n` +
        `  ネット接続後にもう一度 \`npm run vendor:mediapipe\` を実行するか、\n` +
        `  手動で次のファイルを ${MODEL_DST} に置いてください:\n  ${MODEL_URL}`,
    );
  }
}

copyWasm();
await downloadModel();
