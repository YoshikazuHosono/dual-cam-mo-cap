// UI配線・全体フロー（撮影↔編集の画面遷移）。
// 手順2(カメラ2台)→4(リアルタイム3Dプレビュー)→5(3秒カウントダウン録画)→6(編集へ遷移)。

import { getHealth } from "./api";
import { bindCamera, listCameras, populateCameraSelect, type CameraDevice } from "./camera";
import { Calibrator } from "./calibration";
import { CameraGuide } from "./cameraGuide";
import { Editor } from "./editor";
import { POSE_CONNECTIONS, PoseTracker, resultToLandmarks } from "./pose";
import { PreviewSkeleton } from "./preview3d";
import { Recorder } from "./recorder";
import { syncOverlaySize } from "./overlay";
import { installGlobalHandlers, logError, logInfo } from "./log";
import type { Landmark } from "./types";
import { loadAvatar, CompressedModelError } from "./avatar/loadAvatar";
import { resolveBoneMap } from "./avatar/mapResolver";
import { buildBindPanel } from "./avatar/bindUI";
import { coreReady, type BoneMap } from "./avatar/boneMap";
import "./style.css";

type Mode = "capture" | "editor" | "calibrate" | "guide";

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`要素が見つかりません: ${sel}`);
  return el;
};

class App {
  private mode: Mode = "capture";
  private leftVideo = $<HTMLVideoElement>("#video-left");
  private rightVideo = $<HTMLVideoElement>("#video-right");
  private leftOverlay = $<HTMLCanvasElement>("#overlay-left");
  private rightOverlay = $<HTMLCanvasElement>("#overlay-right");
  private leftSelect = $<HTMLSelectElement>("#select-left");
  private rightSelect = $<HTMLSelectElement>("#select-right");
  private recordBtn = $<HTMLButtonElement>("#record-btn");
  private countdownEl = $<HTMLElement>("#countdown");
  private statusEl = $<HTMLElement>("#status");
  private captureSection = $<HTMLElement>("#capture");
  private editorSection = $<HTMLElement>("#editor");
  private calibBtn = $<HTMLButtonElement>("#calib-btn");
  private calibPanel = $<HTMLElement>("#calib-panel");
  private guideBtn = $<HTMLButtonElement>("#guide-btn");
  private guidePanel = $<HTMLElement>("#guide-panel");
  private previewBlock = $<HTMLElement>("#preview-block");
  private calibStatusEl = $<HTMLElement>("#calib-status");
  private avatarFileInput = $<HTMLInputElement>("#avatar-file");
  private avatarToggleWrap = $<HTMLElement>("#avatar-toggle-wrap");
  private avatarToggle = $<HTMLInputElement>("#avatar-toggle");
  private avatarClearBtn = $<HTMLButtonElement>("#avatar-clear");
  private avatarStatusEl = $<HTMLElement>("#avatar-status");
  private avatarBind = $<HTMLDetailsElement>("#avatar-bind");
  private avatarBindBody = $<HTMLElement>("#avatar-bind-body");

  private leftTracker = new PoseTracker();
  private rightTracker = new PoseTracker();
  private preview: PreviewSkeleton;
  private recorder = new Recorder(30);
  private editor: Editor;
  private calibrator: Calibrator;
  private cameras: CameraDevice[] = [];

  // キャラ焼き込み(Stage2)用: 読み込んだモデルの File と現在の BoneMap を保持し、編集画面へ渡す。
  private avatarFile: File | null = null;
  private avatarMap: BoneMap | null = null;

  constructor() {
    this.preview = new PreviewSkeleton($<HTMLCanvasElement>("#preview3d"));
    this.editor = new Editor(this.editorSection, { onBack: () => this.showCapture() });
    this.calibrator = new Calibrator({
      leftVideo: this.leftVideo,
      rightVideo: this.rightVideo,
      leftOverlay: this.leftOverlay,
      rightOverlay: this.rightOverlay,
      container: this.calibPanel,
      overlay: this.countdownEl,
      onExit: () => this.exitCalibration(),
      onCalibrated: (rms) => {
        this.setStatus(
          `キャリブ保存完了 RMS=${rms.toFixed(3)}px。次の録画から正しい奥行きで復元されます。`,
        );
        this.setCalibBadge(true, rms); // 撮影画面のバッジを即更新（サーバー再問い合わせ不要）
      },
    });
    // ガイドは静的パネル。構築時に中身を組むだけで、以降インスタンス参照は不要。
    new CameraGuide(this.guidePanel, { onExit: () => this.exitGuide() });
  }

  async init(): Promise<void> {
    installGlobalHandlers((m) => this.setStatus(m, true));
    logInfo("App init 開始");
    this.setStatus("MediaPipe を初期化中…（初回はモデルDLで数秒）");
    try {
      await Promise.all([this.leftTracker.init(), this.rightTracker.init()]);
      logInfo("MediaPipe 初期化完了");
    } catch (err) {
      logError("MediaPipe 初期化に失敗（ネット接続・WebGLを確認）", {
        message: (err as Error).message,
      });
      this.setStatus("MediaPipe の初期化に失敗しました。ネット接続を確認してください。", true);
      throw err;
    }

    // サーバー/Blender 状況の確認
    try {
      const h = await getHealth();
      this.setCalibBadge(h.has_calibration, h.calibration_rms);
      if (!h.blender_path) {
        this.setStatus("注意: サーバーが Blender を検出できていません。FBX出力には Blender が必要です。", true);
      }
    } catch {
      this.calibStatusEl.textContent = "サーバー未接続";
      this.calibStatusEl.className = "calib-badge";
      this.setStatus("注意: サーバーに接続できません。`reconstruct`/`export` は使えません。", true);
    }

    await this.setupCameras();

    this.setupAvatar();

    this.recordBtn.addEventListener("click", () => this.onRecordClick());
    this.calibBtn.addEventListener("click", () => this.enterCalibration());
    this.guideBtn.addEventListener("click", () => this.enterGuide());
    this.leftSelect.addEventListener("change", () =>
      this.rebind(this.leftVideo, this.leftSelect.value),
    );
    this.rightSelect.addEventListener("change", () =>
      this.rebind(this.rightVideo, this.rightSelect.value),
    );

    requestAnimationFrame((t) => this.loop(t));
  }

  private async setupCameras(): Promise<void> {
    this.cameras = await listCameras();
    logInfo("カメラ検出", { count: this.cameras.length });
    if (this.cameras.length === 0) {
      this.setStatus("カメラが見つかりません。接続と許可を確認してください。", true);
      return;
    }
    populateCameraSelect(this.leftSelect, this.cameras, 0);
    populateCameraSelect(this.rightSelect, this.cameras, this.cameras.length > 1 ? 1 : 0);

    await this.rebind(this.leftVideo, this.leftSelect.value);
    if (this.cameras.length > 1) {
      await this.rebind(this.rightVideo, this.rightSelect.value);
      this.setStatus("カメラ2台を接続しました。録画ボタンで3秒カウントダウン後に記録します。");
    } else {
      this.setStatus(
        "カメラが1台のみです。プレビューは動きますが、3D復元には2台必要です（精度のため2台推奨）。",
        true,
      );
    }
  }

  private async rebind(video: HTMLVideoElement, deviceId: string): Promise<void> {
    if (!deviceId) return;
    try {
      await bindCamera(video, deviceId);
    } catch (err) {
      logError("カメラのバインドに失敗", { deviceId, message: (err as Error).message });
      this.setStatus(`カメラのバインドに失敗: ${(err as Error).message}`, true);
    }
  }

  /** アバター（自分のモデル）の読込・ON/OFF・手動マッピングを配線する。 */
  private setupAvatar(): void {
    this.avatarFileInput.addEventListener("change", () => {
      const file = this.avatarFileInput.files?.[0];
      if (file) void this.onAvatarFile(file);
    });
    this.avatarToggle.addEventListener("change", () => {
      this.preview.setAvatarEnabled(this.avatarToggle.checked);
    });
    this.avatarClearBtn.addEventListener("click", () => this.clearAvatar());
  }

  private async onAvatarFile(file: File): Promise<void> {
    this.avatarStatusEl.textContent = "モデルを読み込み中…";
    try {
      const avatar = await loadAvatar(file);
      const map = resolveBoneMap(avatar);
      this.preview.setAvatar(avatar, map);
      // 焼き込み(Stage2)で編集画面へ渡せるよう File と対応表を保持する。
      this.avatarFile = file;
      this.avatarMap = map;
      // 手動バインドパネル: 変更のたびモデルは保持したまま対応表だけ差し替える。
      buildBindPanel(this.avatarBindBody, avatar, map, (next) => {
        this.avatarMap = next;
        this.preview.updateAvatarMap(next);
        this.reflectAvatarStatus(next);
      });
      this.avatarToggle.checked = true;
      this.preview.setAvatarEnabled(true);
      this.avatarToggleWrap.classList.remove("hidden");
      this.avatarClearBtn.classList.remove("hidden");
      this.avatarBind.classList.remove("hidden");
      // 未対応の骨が残るなら手動マッピングを開いて気づけるようにする。
      this.avatarBind.open = map.coverage < 1;
      this.reflectAvatarStatus(map);
      // 自動マップ結果をログに残す（自動マップが外れたとき bindings を見て原因追跡できる）。
      logInfo("アバター読込", {
        source: avatar.source,
        boneCount: avatar.boneNames.length,
        coverage: map.coverage,
        bindings: map.bindings,
      });
    } catch (err) {
      const msg =
        err instanceof CompressedModelError
          ? err.message
          : `モデルの読込に失敗: ${(err as Error).message}`;
      this.avatarStatusEl.textContent = `⚠ ${msg}`;
      logError("アバター読込失敗", { message: (err as Error).message });
    }
  }

  /** マッピング状況をユーザーに明示（対応した骨数・フォールバックの有無）。 */
  private reflectAvatarStatus(map: BoneMap): void {
    const mapped = Object.values(map.bindings).filter(Boolean).length;
    const total = Object.keys(map.bindings).length;
    if (coreReady(map)) {
      this.avatarStatusEl.textContent = `✅ アバター表示中（骨 ${mapped}/${total} 対応）。録画前の動き確認に使えます。`;
    } else {
      this.avatarStatusEl.textContent =
        `⚠ 主要な骨が対応づきません（${mapped}/${total}）。棒人間のままです。手動マッピングで Hips/腕/脚を割り当ててください。`;
    }
  }

  private clearAvatar(): void {
    this.preview.setAvatar(null, null);
    this.avatarFile = null;
    this.avatarMap = null;
    this.avatarFileInput.value = "";
    this.avatarBindBody.innerHTML = "";
    this.avatarToggleWrap.classList.add("hidden");
    this.avatarClearBtn.classList.add("hidden");
    this.avatarBind.classList.add("hidden");
    this.avatarStatusEl.textContent = "棒人間プレビューに戻しました。";
  }

  private onRecordClick(): void {
    const st = this.recorder.getState();
    if (st === "idle") {
      this.recorder.startCountdown(3);
      this.recordBtn.textContent = "■ 停止";
      logInfo("録画: カウントダウン開始");
    } else if (st === "countdown") {
      // カウントダウン中の停止＝キャンセル
      this.recorder.stop();
      this.recordBtn.textContent = "● 録画";
      this.countdownEl.classList.add("hidden");
    } else {
      const clip = this.recorder.stop();
      this.recordBtn.textContent = "● 録画";
      this.countdownEl.classList.add("hidden");
      logInfo("録画: 停止", { left: clip.left.length, right: clip.right.length, fps: clip.fps });
      if (clip.left.length === 0) {
        this.setStatus("録画フレームがありません。", true);
        return;
      }
      this.showEditor();
      // coreReady なアバターが読込済みなら、編集画面で「キャラ焼き込みFBX」を選べるよう渡す。
      const avatarCtx =
        this.avatarFile && this.avatarMap && coreReady(this.avatarMap)
          ? { file: this.avatarFile, map: this.avatarMap }
          : null;
      this.editor.show(clip, avatarCtx);
    }
  }

  private loop(t: number): void {
    if (this.mode === "capture") {
      const leftLm = this.detectAndDraw(this.leftTracker, this.leftVideo, this.leftOverlay, t, true);
      const rightLm = this.detectAndDraw(
        this.rightTracker,
        this.rightVideo,
        this.rightOverlay,
        t,
        false,
      );

      // カウントダウン/録画の進行
      const count = this.recorder.tick(t, leftLm, rightLm);
      if (count !== null) {
        this.countdownEl.textContent = String(count);
        this.countdownEl.classList.remove("hidden");
      } else if (this.recorder.getState() !== "countdown") {
        this.countdownEl.classList.add("hidden");
      }
      if (this.recorder.getState() === "recording") {
        this.setStatus(`● 録画中… ${this.recorder.frameCount()} フレーム`);
      }

      this.preview.render();
    }
    requestAnimationFrame((tt) => this.loop(tt));
  }

  /**
   * 1台分の検出＋オーバーレイ描画。左カメラの worldLandmarks で3Dプレビューも更新する。
   * 戻り値は正規化ランドマーク（録画バッファ用）。
   */
  private detectAndDraw(
    tracker: PoseTracker,
    video: HTMLVideoElement,
    overlay: HTMLCanvasElement,
    t: number,
    isLeft: boolean,
  ): Landmark[] {
    const result = tracker.detect(video, t);
    const lm = resultToLandmarks(result);
    this.drawOverlay(overlay, video, lm);

    if (isLeft && result && result.worldLandmarks.length > 0) {
      const world: Landmark[] = result.worldLandmarks[0].map((l) => ({
        x: l.x,
        y: l.y,
        z: l.z,
        visibility: l.visibility ?? 1,
      }));
      this.preview.update(world);
    }
    return lm;
  }

  private drawOverlay(canvas: HTMLCanvasElement, video: HTMLVideoElement, lm: Landmark[]): void {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    // 動画と同じ実解像度に揃えてから描く（端での点ズレ防止。詳細は overlay.ts）。
    syncOverlaySize(canvas, video);
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    if (lm.length === 0) return;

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
      if ((p.visibility ?? 1) < 0.3) continue;
      ctx.beginPath();
      ctx.arc(p.x * w, p.y * h, 3, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  private showEditor(): void {
    this.mode = "editor";
    this.captureSection.classList.add("hidden");
    this.editorSection.classList.remove("hidden");
  }

  private showCapture(): void {
    this.mode = "capture";
    this.editorSection.classList.add("hidden");
    this.captureSection.classList.remove("hidden");
    this.setStatus("撮影画面に戻りました。");
  }

  private enterCalibration(): void {
    if (this.cameras.length < 2) {
      this.setStatus("キャリブレーションには2台のカメラが必要です。", true);
      return;
    }
    this.mode = "calibrate";
    this.previewBlock.classList.add("hidden");
    this.recordBtn.classList.add("hidden");
    this.calibBtn.classList.add("hidden");
    this.guideBtn.classList.add("hidden");
    this.clearOverlays();
    this.calibPanel.classList.remove("hidden");
    this.calibrator.reset();
    logInfo("キャリブ画面へ");
  }

  private exitCalibration(): void {
    this.mode = "capture";
    this.calibrator.stop(); // ライブ検出ループと大きな文字案内を止める
    this.countdownEl.classList.add("hidden");
    this.calibPanel.classList.add("hidden");
    this.previewBlock.classList.remove("hidden");
    this.recordBtn.classList.remove("hidden");
    this.calibBtn.classList.remove("hidden");
    this.guideBtn.classList.remove("hidden");
    this.clearOverlays();
    this.setStatus("撮影画面に戻りました。");
  }

  /** カメラ設置ガイド（撮影前の配置決め）。カメラ未接続でも開ける静的案内。 */
  private enterGuide(): void {
    this.mode = "guide";
    this.previewBlock.classList.add("hidden");
    this.recordBtn.classList.add("hidden");
    this.calibBtn.classList.add("hidden");
    this.guideBtn.classList.add("hidden");
    this.guidePanel.classList.remove("hidden");
  }

  private exitGuide(): void {
    this.mode = "capture";
    this.guidePanel.classList.add("hidden");
    this.previewBlock.classList.remove("hidden");
    this.recordBtn.classList.remove("hidden");
    this.calibBtn.classList.remove("hidden");
    this.guideBtn.classList.remove("hidden");
    this.setStatus("撮影画面に戻りました。");
  }

  private clearOverlays(): void {
    for (const ov of [this.leftOverlay, this.rightOverlay]) {
      ov.getContext("2d")?.clearRect(0, 0, ov.width, ov.height);
    }
  }

  private setStatus(msg: string, warn = false): void {
    this.statusEl.textContent = msg;
    this.statusEl.classList.toggle("warn", warn);
  }

  /** 撮影画面のキャリブ状態バッジ（手順4の前提が満たされているかをユーザーに明示）。 */
  private setCalibBadge(calibrated: boolean, rms: number | null): void {
    const el = this.calibStatusEl;
    if (calibrated) {
      const err = rms != null ? ` 誤差 RMS=${rms.toFixed(3)}px` : "";
      el.textContent = `✅ キャリブ済み${err}`;
      el.className = "calib-badge ok";
    } else {
      el.textContent = "⚠ 未キャリブ（録画前にキャリブ推奨）";
      el.className = "calib-badge warn";
    }
  }
}

window.addEventListener("DOMContentLoaded", () => {
  const app = new App();
  app.init().catch((err) => {
    logError("init 失敗", { message: (err as Error).message, stack: (err as Error).stack });
    const s = document.querySelector("#status");
    if (s) s.textContent = `初期化エラー: ${(err as Error).message}`;
  });
});
