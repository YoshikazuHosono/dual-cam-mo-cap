// MediaPipe Pose Landmarker ラッパ。各<video>につき1インスタンス（VIDEOモードは
// ストリームごとに時間状態を持つため、2台なら2つ作る）。

import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";
import type { PoseLandmarkerResult } from "@mediapipe/tasks-vision";
import type { Landmark } from "./types";

// WASM/モデルはローカル同梱物を使う（完全オフライン運用＝起動後ネット不要）。
// 実体は scripts/vendor-mediapipe.mjs が public/mediapipe/ 配下に用意し、FastAPI/Vite とも
// root 配信なので絶対パスで確実に解決できる。ファイル名は vendor スクリプトの出力と一致必須。
const WASM_PATH = "/mediapipe/wasm";
const MODEL_URL = "/mediapipe/models/pose_landmarker_lite.task";

/** MediaPipe POSE のボーン接続（プレビュー描画用）。 */
export const POSE_CONNECTIONS = PoseLandmarker.POSE_CONNECTIONS;

export class PoseTracker {
  private landmarker: PoseLandmarker | null = null;
  private lastTs = -1;

  async init(): Promise<void> {
    const vision = await FilesetResolver.forVisionTasks(WASM_PATH);
    const opts = {
      baseOptions: { modelAssetPath: MODEL_URL, delegate: "GPU" as const },
      runningMode: "VIDEO" as const,
      numPoses: 1,
    };
    try {
      this.landmarker = await PoseLandmarker.createFromOptions(vision, opts);
    } catch {
      // GPUデリゲートが使えない環境ではCPUへフォールバック
      this.landmarker = await PoseLandmarker.createFromOptions(vision, {
        ...opts,
        baseOptions: { modelAssetPath: MODEL_URL, delegate: "CPU" },
      });
    }
  }

  /** monotonic な timestampMs が必須。前回以下なら null。 */
  detect(video: HTMLVideoElement, timestampMs: number): PoseLandmarkerResult | null {
    if (!this.landmarker) return null;
    if (video.readyState < 2) return null; // フレーム未到着
    if (timestampMs <= this.lastTs) return null;
    this.lastTs = timestampMs;
    return this.landmarker.detectForVideo(video, timestampMs);
  }

  close(): void {
    this.landmarker?.close();
    this.landmarker = null;
  }
}

/** 検出結果(1人目)を共有型 Landmark[] に変換。未検出なら空配列。 */
export function resultToLandmarks(result: PoseLandmarkerResult | null): Landmark[] {
  if (!result || result.landmarks.length === 0) return [];
  return result.landmarks[0].map((l) => ({
    x: l.x,
    y: l.y,
    z: l.z ?? 0,
    visibility: l.visibility ?? 1,
  }));
}
