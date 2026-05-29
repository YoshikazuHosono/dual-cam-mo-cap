// MediaPipe Pose Landmarker ラッパ。各<video>につき1インスタンス（VIDEOモードは
// ストリームごとに時間状態を持つため、2台なら2つ作る）。

import { FilesetResolver, PoseLandmarker } from "@mediapipe/tasks-vision";
import type { PoseLandmarkerResult } from "@mediapipe/tasks-vision";
import type { Landmark } from "./types";

// 初回のみネット接続が必要（以降ブラウザキャッシュ）。オフライン運用したい場合は
// これらをローカル配信に差し替える（README参照）。
const WASM_PATH = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.18/wasm";
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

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
