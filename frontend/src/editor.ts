// 編集画面（手順7）：先頭・終端のトリミングのみ。完了でFBX書き出し（手順8）。
// スコープは「開始/終了フレームの2点指定」に限定。凝った編集は入れない。

import { downloadBlob, exportFbx, exportRetargetFbx, reconstruct } from "./api";
import { logError, logInfo } from "./log";
import { POSE_CONNECTIONS } from "./pose";
import type { RecordedClip, UpAxis } from "./types";
import type { BoneMap } from "./avatar/boneMap";
import { APP_VERSION } from "./version";

export interface EditorCallbacks {
  onBack: () => void;
}

/** 編集画面に持ち込むアバター（キャラ焼き込み出力 Stage2 用）。coreReady なときだけ渡される。 */
export interface AvatarBakeContext {
  file: File; // 利用者が読み込んだ元モデル（サーバーへ送って Blender で焼く）
  map: BoneMap; // 人体骨→モデル骨の対応表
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
  private levelInput!: HTMLInputElement;
  private exportBtn!: HTMLButtonElement;
  private filenameInput!: HTMLInputElement;
  private playBtn!: HTMLButtonElement;
  private bakeWrap!: HTMLElement;
  private bakeInput!: HTMLInputElement;

  // キャラ焼き込み(Stage2): 撮影画面でアバターを読込済みなら、ここでモデルへ焼ける。
  private avatar: AvatarBakeContext | null = null;

  // 再生（手順7プレビュー）: 選択範囲を fps に沿って自動スクラブする。
  private playing = false;
  private playRaf = 0;

  constructor(container: HTMLElement, private cb: EditorCallbacks) {
    this.root = container;
    this.build();
  }

  private build(): void {
    this.root.innerHTML = `
      <h2>編集 — トリミング</h2>
      <p class="hint">先頭と終端をスライダーで選ぶだけ。中央のプレビューで位置を確認できます。</p>
      <canvas class="trim-preview" width="960" height="720"></canvas>
      <div class="play-row">
        <button class="btn-play btn-mini">▶ 再生</button>
      </div>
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
        <label title="カメラの俯角/ロール由来の前傾・斜めを補正します。意図的に傾く演技では外してください。">
          <input type="checkbox" class="opt-level" checked /> 床の傾きを自動補正
        </label>
      </div>
      <label class="bake-opt hidden" title="撮影前に読み込んだ自分のモデルに、今のモーションを焼き込んで出力します。">
        <input type="checkbox" class="opt-bake" /> 自分のモデルに焼き込んで出力する（キャラ入りFBX）
      </label>
      <p class="bake-hint hint hidden">※ メッシュ＋スケルトン入りの大きめFBXになります。手首/足首の細かい曲げは入りません。</p>
      <div class="trim-row">
        <label>ファイル名</label>
        <input type="text" class="opt-filename" placeholder="(自動生成)" />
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
    this.levelInput = this.root.querySelector(".opt-level")!;
    this.exportBtn = this.root.querySelector(".btn-export")!;
    this.filenameInput = this.root.querySelector(".opt-filename")!;
    this.playBtn = this.root.querySelector(".btn-play")!;
    this.bakeWrap = this.root.querySelector(".bake-opt")!;
    this.bakeInput = this.root.querySelector(".opt-bake")!;
    // 焼き込みの ON/OFF で既定ファイル名のプレースホルダを切り替える（character ↔ mocap）。
    this.bakeInput.addEventListener("change", () => {
      this.filenameInput.placeholder = this.defaultFilename();
    });

    // 手動でスクラブ/トリミングを動かしたら再生は止める（ユーザー操作優先）。
    this.scrub.addEventListener("input", () => {
      this.stopPlay();
      this.draw();
    });
    this.startInput.addEventListener("input", () => {
      this.stopPlay();
      this.onTrimChange("start");
    });
    this.endInput.addEventListener("input", () => {
      this.stopPlay();
      this.onTrimChange("end");
    });
    this.playBtn.addEventListener("click", () => this.togglePlay());
    this.root.querySelector(".btn-back")!.addEventListener("click", () => {
      this.stopPlay();
      this.cb.onBack();
    });
    this.exportBtn.addEventListener("click", () => void this.doExport());
  }

  show(clip: RecordedClip, avatar: AvatarBakeContext | null = null): void {
    this.stopPlay();
    this.clip = clip;
    // 焼き込み(Stage2)はアバター読込済みのときだけ選べる。未読込なら隠して常にOFF。
    this.avatar = avatar;
    this.bakeInput.checked = false;
    this.bakeWrap.classList.toggle("hidden", !avatar);
    (this.root.querySelector(".bake-hint") as HTMLElement).classList.toggle("hidden", !avatar);
    const last = Math.max(0, clip.left.length - 1);
    for (const el of [this.scrub, this.startInput, this.endInput]) {
      el.min = "0";
      el.max = String(last);
    }
    this.startInput.value = "0";
    this.endInput.value = String(last);
    this.scrub.value = "0";
    this.status.textContent = "";
    // ファイル名は空欄なら自動生成。期待値をプレースホルダで提示する。
    this.filenameInput.value = "";
    this.filenameInput.placeholder = this.defaultFilename();
    this.updateInfo();
    this.draw();
  }

  /** 選択範囲(start..end)を fps に沿って自動スクラブして再生する。 */
  private togglePlay(): void {
    if (this.playing) this.stopPlay();
    else this.startPlay();
  }

  private startPlay(): void {
    if (!this.clip) return;
    const s = Number(this.startInput.value);
    const e = Number(this.endInput.value);
    if (e <= s) return; // 1枚だけなら再生する意味がない
    this.playing = true;
    this.playBtn.textContent = "⏸ 停止";

    const fps = this.clip.fps || 30;
    // 範囲外にいたら先頭から。fractional に持って fps の速度で進める。
    let pos = Number(this.scrub.value);
    if (pos < s || pos >= e) pos = s;
    let last = performance.now();

    const step = (now: number): void => {
      if (!this.playing) return;
      pos += ((now - last) / 1000) * fps;
      last = now;
      if (pos >= e) {
        this.scrub.value = String(e);
        this.draw();
        this.stopPlay();
        return;
      }
      this.scrub.value = String(Math.floor(pos));
      this.draw();
      this.playRaf = requestAnimationFrame(step);
    };
    this.playRaf = requestAnimationFrame(step);
  }

  private stopPlay(): void {
    this.playing = false;
    if (this.playRaf) cancelAnimationFrame(this.playRaf);
    this.playRaf = 0;
    this.playBtn.textContent = "▶ 再生";
  }

  private pad2(n: number): string {
    return String(n).padStart(2, "0");
  }

  /** 出力FBXの既定ファイル名: dualcam_<mocap|character>_v<version>_<YYYYMMDD-HHMM>.fbx */
  private defaultFilename(): string {
    const d = new Date();
    const ts =
      `${d.getFullYear()}${this.pad2(d.getMonth() + 1)}${this.pad2(d.getDate())}` +
      `-${this.pad2(d.getHours())}${this.pad2(d.getMinutes())}`;
    const kind = this.bakeInput?.checked ? "character" : "mocap";
    return `dualcam_${kind}_v${APP_VERSION}_${ts}.fbx`;
  }

  /** 入力欄が空なら自動生成名、入力があればそれを採用（不正文字除去＋.fbx補完）。 */
  private resolveFilename(): string {
    const raw = this.filenameInput.value.trim();
    if (!raw) return this.defaultFilename();
    const safe = raw.replace(/[\\/:*?"<>|]/g, "_");
    return safe.toLowerCase().endsWith(".fbx") ? safe : `${safe}.fbx`;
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
    this.stopPlay();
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

      const options = {
        scale: Number(this.scaleInput.value) || 1.0,
        up_axis: this.axisSelect.value as UpAxis,
        fps: recon.fps,
        level_ground: this.levelInput.checked,
      };
      const baking = this.bakeInput.checked && this.avatar;
      let blob: Blob;
      if (baking && this.avatar) {
        this.status.textContent = "Blender でモデルに焼き込み中…（モデルにより数十秒）";
        blob = await exportRetargetFbx(
          recon.fps,
          recon.frames,
          options,
          this.avatar.map,
          this.avatar.file,
        );
      } else {
        this.status.textContent = "Blender で FBX 生成中…（数秒）";
        blob = await exportFbx(recon.fps, recon.frames, options);
      }
      const filename = this.resolveFilename();
      downloadBlob(blob, filename);
      this.status.textContent = `完了！ ${filename} をダウンロードしました。`;
      logInfo("export 完了", {
        frames: recon.frames.length,
        fps: recon.fps,
        filename,
        baked: Boolean(baking),
      });
    } catch (err) {
      this.status.textContent = `エラー: ${(err as Error).message}`;
      logError("export 失敗", { message: (err as Error).message });
    } finally {
      this.exportBtn.disabled = false;
    }
  }
}
