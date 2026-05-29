// 録画：3秒カウントダウン → 2視点フレームのバッファリング（手順5・6）。
// 状態機械を main の毎フレームループから tick() で駆動する。

import type { Frame, Landmark, RecordedClip } from "./types";

export type RecorderState = "idle" | "countdown" | "recording";

export class Recorder {
  private state: RecorderState = "idle";
  private left: Frame[] = [];
  private right: Frame[] = [];
  private startTime = 0;
  private countdownEnd = 0;
  private nominalFps: number;

  constructor(nominalFps = 30) {
    this.nominalFps = nominalFps;
  }

  getState(): RecorderState {
    return this.state;
  }

  isActive(): boolean {
    return this.state !== "idle";
  }

  /** 現在バッファ済みのフレーム数（録画中のUI表示用）。 */
  frameCount(): number {
    return this.left.length;
  }

  /** カウントダウン開始（既定3秒、手順5）。完了後に recording へ自動遷移。 */
  startCountdown(seconds = 3): void {
    this.left = [];
    this.right = [];
    this.state = "countdown";
    this.countdownEnd = performance.now() + seconds * 1000;
  }

  /**
   * 毎フレーム呼ぶ。countdown 中は残り秒（3,2,1）を返し、recording 中はフレームを記録して null。
   */
  tick(nowMs: number, leftLm: Landmark[], rightLm: Landmark[]): number | null {
    if (this.state === "countdown") {
      const remainMs = this.countdownEnd - nowMs;
      if (remainMs <= 0) {
        this.state = "recording";
        this.startTime = nowMs;
        return null;
      }
      return Math.ceil(remainMs / 1000);
    }
    if (this.state === "recording") {
      const t = (nowMs - this.startTime) / 1000;
      this.left.push({ t, landmarks: leftLm });
      this.right.push({ t, landmarks: rightLm });
    }
    return null;
  }

  /** 録画停止。実測タイムスタンプから実fpsを推定したクリップを返す。 */
  stop(): RecordedClip {
    this.state = "idle";
    let fps = this.nominalFps;
    const n = this.left.length;
    if (n >= 2) {
      const dur = this.left[n - 1].t - this.left[0].t;
      if (dur > 0) fps = (n - 1) / dur;
    }
    return { fps, left: this.left, right: this.right };
  }
}
