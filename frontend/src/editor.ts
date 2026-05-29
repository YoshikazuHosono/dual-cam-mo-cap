// 編集画面（手順7）：先頭・終端のトリミングのみ。完了でFBX書き出し（手順8）。
// スコープは「開始/終了フレームの2点指定」に限定。凝った編集は入れない。

import { downloadBlob, exportFbx, reconstruct } from "./api";
import { logError, logInfo } from "./log";
import { POSE_CONNECTIONS } from "./pose";
import type { RecordedClip, UpAxis } from "./types";

export interface EditorCallbacks {
  onBack: () => void;
}

export class Editor {
  private clip: RecordedClip | null = null;
  private root: HTMLElement;
  private scrub!: HTMLInputElement;
  private startInput!: HTMLInputElement;
  private endInput!: HTMLInputElement;
  private info!: HTMLElement;
  private status!: HTMLElement;
  private canvas!: HTMLCanvasElement;
  private scaleInput!: HTMLInputElement;
  private axisSelect!: HTMLSelectElement;
  private exportBtn!: HTMLButtonElement;

  constructor(container: HTMLElement, private cb: EditorCallbacks) {
    this.root = container;
    this.build();
  }

  private build(): void {
    this.root.innerHTML = `
      <h2>編集 — トリミング</h2>
      <p class="hint">先頭と終端をスライダーで選ぶだけ。中央のプレビューで位置を確認できます。</p>
      <canvas class="trim-preview" width="320" height="240"></canvas>
      <div class="trim-row">
        <label>プレビュー位置</label>
        <input type="range" class="scrub" min="0" max="0" value="0" />
      </div>
      <div class="trim-row">
        <label>開始フレーム</label>
        <input type="range" class="trim-start" min="0" max="0" value="0" />
      </div>
      <div class="trim-row">
        <label>終了フレーム</label>
        <input type="range" class="trim-end" min="0" max="0" value="0" />
      </div>
      <p class="trim-info"></p>
      <div class="export-opts">
        <label>スケール <input type="number" class="opt-scale" value="1.0" step="0.1" min="0.01" /></label>
        <label>上方向
          <select class="opt-axis">
            <option value="Y" selected>Y-up (Unity標準)</option>
            <option value="Z">Z-up (Blender)</option>
          </select>
        </label>
      </div>
      <div class="btn-row">
        <button class="btn-back">やり直す</button>
        <button class="btn-export">FBX を書き出す</button>
      </div>
      <p class="export-status"></p>
    `;

    this.canvas = this.root.querySelector(".trim-preview")!;
    this.scrub = this.root.querySelector(".scrub")!;
    this.startInput = this.root.querySelector(".trim-start")!;
    this.endInput = this.root.querySelector(".trim-end")!;
    this.info = this.root.querySelector(".trim-info")!;
    this.status = this.root.querySelector(".export-status")!;
    this.scaleInput = this.root.querySelector(".opt-scale")!;
    this.axisSelect = this.root.querySelector(".opt-axis")!;
    this.exportBtn = this.root.querySelector(".btn-export")!;

    this.scrub.addEventListener("input", () => this.draw());
    this.startInput.addEventListener("input", () => this.onTrimChange("start"));
    this.endInput.addEventListener("input", () => this.onTrimChange("end"));
    this.root.querySelector(".btn-back")!.addEventListener("click", () => this.cb.onBack());
    this.exportBtn.addEventListener("click", () => void this.doExport());
  }

  show(clip: RecordedClip): void {
    this.clip = clip;
    const last = Math.max(0, clip.left.length - 1);
    for (const el of [this.scrub, this.startInput, this.endInput]) {
      el.min = "0";
      el.max = String(last);
    }
    this.startInput.value = "0";
    this.endInput.value = String(last);
    this.scrub.value = "0";
    this.status.textContent = "";
    this.updateInfo();
    this.draw();
  }

  private onTrimChange(which: "start" | "end"): void {
    let s = Number(this.startInput.value);
    let e = Number(this.endInput.value);
    if (s > e) {
      // 追い越したら相手を押す
      if (which === "start") e = s;
      else s = e;
      this.startInput.value = String(s);
      this.endInput.value = String(e);
    }
    // スクラブをいじったハンドルに追従させて確認しやすく
    this.scrub.value = String(which === "start" ? s : e);
    this.updateInfo();
    this.draw();
  }

  private updateInfo(): void {
    if (!this.clip) return;
    const s = Number(this.startInput.value);
    const e = Number(this.endInput.value);
    const n = e - s + 1;
    const dur = n / (this.clip.fps || 30);
    this.info.textContent = `選択: フレーム ${s}–${e}（${n}枚 / 約${dur.toFixed(2)}秒, ${this.clip.fps.toFixed(1)}fps）`;
  }

  /** 左カメラの2Dスケルトンをスクラブ位置で描く。 */
  private draw(): void {
    if (!this.clip) return;
    const ctx = this.canvas.getContext("2d");
    if (!ctx) return;
    const w = this.canvas.width;
    const h = this.canvas.height;
    ctx.fillStyle = "#14161c";
    ctx.fillRect(0, 0, w, h);

    const idx = Math.min(Number(this.scrub.value), this.clip.left.length - 1);
    const frame = this.clip.left[idx];
    if (!frame || frame.landmarks.length === 0) {
      ctx.fillStyle = "#888";
      ctx.fillText("(検出なし)", 10, 20);
      return;
    }
    const lm = frame.landmarks;
    ctx.strokeStyle = "#ff7043";
    ctx.lineWidth = 2;
    for (const c of POSE_CONNECTIONS) {
      const a = lm[c.start];
      const b = lm[c.end];
      if (!a || !b) continue;
      ctx.beginPath();
      ctx.moveTo(a.x * w, a.y * h);
      ctx.lineTo(b.x * w, b.y * h);
      ctx.stroke();
    }
    ctx.fillStyle = "#4fc3f7";
    for (const p of lm) {
      ctx.beginPath();
      ctx.arc(p.x * w, p.y * h, 3, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  private async doExport(): Promise<void> {
    if (!this.clip) return;
    const s = Number(this.startInput.value);
    const e = Number(this.endInput.value);
    const clip: RecordedClip = {
      fps: this.clip.fps,
      left: this.clip.left.slice(s, e + 1),
      right: this.clip.right.slice(s, e + 1),
    };

    this.exportBtn.disabled = true;
    logInfo("export 開始", { start: s, end: e, frames: clip.left.length });
    try {
      this.status.textContent = "三角測量で3D復元中…";
      const recon = await reconstruct(clip);

      this.status.textContent = "Blender で FBX 生成中…（数秒）";
      const options = {
        scale: Number(this.scaleInput.value) || 1.0,
        up_axis: this.axisSelect.value as UpAxis,
        fps: recon.fps,
      };
      const blob = await exportFbx(recon.fps, recon.frames, options);
      downloadBlob(blob, "dualcam_mocap.fbx");
      this.status.textContent = "完了！FBX をダウンロードしました。";
      logInfo("export 完了", { frames: recon.frames.length, fps: recon.fps });
    } catch (err) {
      this.status.textContent = `エラー: ${(err as Error).message}`;
      logError("export 失敗", { message: (err as Error).message });
    } finally {
      this.exportBtn.disabled = false;
    }
  }
}
