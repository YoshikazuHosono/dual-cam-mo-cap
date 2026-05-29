// キャリブレーション画面（手順: 撮影と同じ流れでステレオキャリブ）。
// 既存の2つの<video>からフレームを取り、ペアごとに /calibrate/detect で検出可否を確認。
// 十分集まったら /calibrate でキャリブ実行・保存する。

import { calibrateDetect, calibrateRun } from "./api";
import { logError, logInfo } from "./log";

const MIN_PAIRS = 8; // これ以上で実行可能（推奨は15前後）

export interface CalibratorRefs {
  leftVideo: HTMLVideoElement;
  rightVideo: HTMLVideoElement;
  leftOverlay: HTMLCanvasElement;
  rightOverlay: HTMLCanvasElement;
  container: HTMLElement;
  onExit: () => void;
  onCalibrated: (rms: number) => void;
}

export class Calibrator {
  private leftBlobs: Blob[] = [];
  private rightBlobs: Blob[] = [];
  private capturing = false;
  private cols!: HTMLInputElement;
  private rows!: HTMLInputElement;
  private square!: HTMLInputElement;
  private captureBtn!: HTMLButtonElement;
  private runBtn!: HTMLButtonElement;
  private status!: HTMLElement;
  private count!: HTMLElement;

  constructor(private refs: CalibratorRefs) {
    this.build();
  }

  private build(): void {
    this.refs.container.innerHTML = `
      <h2>ステレオキャリブレーション</h2>
      <p class="hint">チェッカーボードを<b>両方のカメラに同時に映る位置</b>で持ち、角度・距離・画面の四隅を変えながら15枚ほど撮ります。</p>
      <div class="export-opts">
        <label>内側コーナー 列 <input type="number" class="cb-cols" value="9" min="3" style="width:60px"></label>
        <label>行 <input type="number" class="cb-rows" value="6" min="3" style="width:60px"></label>
        <label>1マス(mm) <input type="number" class="cb-mm" value="25" min="1" step="0.5" style="width:70px"></label>
      </div>
      <div class="btn-row">
        <button class="cb-capture">ペアを撮影</button>
        <button class="cb-run" disabled>キャリブ実行</button>
        <button class="btn-back cb-back">戻る</button>
      </div>
      <p class="cb-count">撮影ペア: 0</p>
      <p class="export-status cb-status"></p>
    `;
    const q = <T extends HTMLElement>(s: string): T => this.refs.container.querySelector<T>(s)!;
    this.cols = q(".cb-cols");
    this.rows = q(".cb-rows");
    this.square = q(".cb-mm");
    this.captureBtn = q(".cb-capture");
    this.runBtn = q(".cb-run");
    this.status = q(".cb-status");
    this.count = q(".cb-count");

    this.captureBtn.addEventListener("click", () => void this.capturePair());
    this.runBtn.addEventListener("click", () => void this.runCalibration());
    q(".cb-back").addEventListener("click", () => this.refs.onExit());
  }

  /** 画面に入るたびに状態をリセット。 */
  reset(): void {
    this.leftBlobs = [];
    this.rightBlobs = [];
    this.updateCount();
    this.status.textContent = "";
    this.clearOverlay(this.refs.leftOverlay);
    this.clearOverlay(this.refs.rightOverlay);
  }

  private updateCount(): void {
    const n = this.leftBlobs.length;
    this.count.textContent = `撮影ペア: ${n}${n >= MIN_PAIRS ? "（実行可能）" : `（あと${MIN_PAIRS - n}）`}`;
    this.runBtn.disabled = n < MIN_PAIRS;
  }

  private grabFrame(video: HTMLVideoElement): Promise<Blob> {
    const c = document.createElement("canvas");
    c.width = video.videoWidth || 1280;
    c.height = video.videoHeight || 720;
    c.getContext("2d")!.drawImage(video, 0, 0, c.width, c.height);
    return new Promise((resolve, reject) =>
      c.toBlob((b) => (b ? resolve(b) : reject(new Error("フレーム取得に失敗"))), "image/jpeg", 0.9),
    );
  }

  private clearOverlay(overlay: HTMLCanvasElement): void {
    overlay.getContext("2d")?.clearRect(0, 0, overlay.width, overlay.height);
  }

  private drawCorners(overlay: HTMLCanvasElement, corners: number[][], ok: boolean): void {
    const ctx = overlay.getContext("2d");
    if (!ctx) return;
    const w = overlay.width;
    const h = overlay.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = ok ? "#7CFC00" : "#ff5252";
    for (const [x, y] of corners) {
      ctx.beginPath();
      ctx.arc(x * w, y * h, 3, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  private async capturePair(): Promise<void> {
    if (this.capturing) return;
    this.capturing = true;
    this.captureBtn.disabled = true;
    try {
      const [lb, rb] = await Promise.all([
        this.grabFrame(this.refs.leftVideo),
        this.grabFrame(this.refs.rightVideo),
      ]);
      const cols = Number(this.cols.value);
      const rows = Number(this.rows.value);
      const det = await calibrateDetect(lb, rb, cols, rows);
      this.drawCorners(this.refs.leftOverlay, det.corners_left, det.found_left);
      this.drawCorners(this.refs.rightOverlay, det.corners_right, det.found_right);
      if (det.found_left && det.found_right) {
        this.leftBlobs.push(lb);
        this.rightBlobs.push(rb);
        this.updateCount();
        this.status.textContent = "OK: 両カメラで検出。角度を変えて続けて。";
      } else {
        const miss = [!det.found_left && "左", !det.found_right && "右"].filter(Boolean).join("・");
        this.status.textContent = `${miss}で未検出。ボードを平らに・全体が映るように。`;
      }
    } catch (err) {
      this.status.textContent = `エラー: ${(err as Error).message}`;
      logError("calibrate detect 失敗", { message: (err as Error).message });
    } finally {
      this.capturing = false;
      this.captureBtn.disabled = false;
    }
  }

  private async runCalibration(): Promise<void> {
    this.runBtn.disabled = true;
    this.captureBtn.disabled = true;
    logInfo("calibrate 実行", { pairs: this.leftBlobs.length });
    try {
      this.status.textContent = "キャリブレーション計算中…";
      const cols = Number(this.cols.value);
      const rows = Number(this.rows.value);
      const mm = Number(this.square.value);
      const res = await calibrateRun(this.leftBlobs, this.rightBlobs, cols, rows, mm);
      this.status.textContent = `完了！ 再投影誤差 RMS=${res.rms_px.toFixed(3)}px（1.0未満が目安）`;
      logInfo("calibrate 完了", { rms: res.rms_px });
      this.refs.onCalibrated(res.rms_px);
    } catch (err) {
      this.status.textContent = `エラー: ${(err as Error).message}`;
      logError("calibrate 実行 失敗", { message: (err as Error).message });
    } finally {
      this.captureBtn.disabled = false;
      this.updateCount();
    }
  }
}
