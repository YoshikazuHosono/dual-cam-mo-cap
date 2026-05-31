// キャリブレーション画面（手順: 撮影と同じ流れでステレオキャリブ）。
// 既存の2つの<video>からフレームを取り、ペアごとに /calibrate/detect で検出可否を確認。
// 十分集まったら /calibrate でキャリブ実行・保存する。
//
// ソロ実施対応（STATUS B）:
//  - ライブ検出: 画面に入っている間つねに ~2.5fps で検出し、緑/赤の点をオーバーレイ表示。
//  - 自動撮影: トグルON中は「両カメラ緑 → 3秒カウントダウン → 自動撮影 → 5秒クールタイム」を繰り返す。
//  - 大きな文字案内: カメラ前の実施者はPC画面が見えないので、録画と同じ #countdown オーバーレイに
//    画面いっぱいの文字（「映してね」「3,2,1」「OK」等）を出す。

import { calibrateDetect, calibrateRun } from "./api";
import { logError, logInfo } from "./log";
import { syncOverlaySize } from "./overlay";

const MIN_PAIRS = 8; // これ以上で「キャリブ実行」が押せる
const TARGET_PAIRS = 20; // 自動撮影はこの枚数で自動停止（15〜20でRMSはほぼ頭打ち。上限ではなく止め時の目安）
const TICK_MS = 100; // 状態機械の更新間隔（カウントダウンの滑らかさ用）
const DETECT_INTERVAL_MS = 400; // 検出POSTのスロットル（~2.5fps）。サーバー負荷を抑える
const COUNTDOWN_MS = 3000; // 緑が揃ってから自動撮影までの猶予（手順5と同じ3秒）
const COOLDOWN_MS = 5000; // 撮影後、次の検出を始めるまでのクールタイム

type Phase = "search" | "countdown" | "cooldown";

export interface CalibratorRefs {
  leftVideo: HTMLVideoElement;
  rightVideo: HTMLVideoElement;
  leftOverlay: HTMLCanvasElement;
  rightOverlay: HTMLCanvasElement;
  container: HTMLElement;
  overlay: HTMLElement; // 画面いっぱいの大きな文字案内（#countdown を流用）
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
  private autoBtn!: HTMLButtonElement;
  private runBtn!: HTMLButtonElement;
  private status!: HTMLElement;
  private count!: HTMLElement;

  // ライブ検出 / 自動撮影の状態
  private timer: number | null = null;
  private detecting = false;
  private lastDetectAt = 0;
  private lastBothGreen = false;
  private latestLeft: Blob | null = null; // 直近で「両カメラ緑」だったペア（自動撮影で採用）
  private latestRight: Blob | null = null;
  private autoMode = false;
  private phase: Phase = "search";
  private phaseUntil = 0; // performance.now() 基準の終了時刻（countdown/cooldown）
  private guideHideTimer: number | null = null; // 「集まった」案内を一定時間で自動的に消すタイマー

  constructor(private refs: CalibratorRefs) {
    this.build();
  }

  private build(): void {
    this.refs.container.innerHTML = `
      <h2>ステレオキャリブレーション</h2>
      <p class="hint">チェッカーボードを<b>両方のカメラに同時に映る位置</b>で持ち、角度・距離・画面の四隅を変えながら撮ります。<br>
      ひとりで行うときは<b>「自動撮影」</b>をONに。両カメラで緑の点が揃うと3秒カウント後に自動で撮り、<b>${TARGET_PAIRS}枚そろうと自動で止まります</b>（${MIN_PAIRS}枚あればいつでも実行可）。</p>
      <div class="export-opts">
        <label>内側コーナー 列 <input type="number" class="cb-cols" value="9" min="3" style="width:60px"></label>
        <label>行 <input type="number" class="cb-rows" value="6" min="3" style="width:60px"></label>
        <label>1マス(mm) <input type="number" class="cb-mm" value="25" min="1" step="0.5" style="width:70px"></label>
      </div>
      <div class="btn-row">
        <button class="cb-auto">自動撮影: OFF</button>
        <button class="cb-capture">手動でペアを撮影</button>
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
    this.autoBtn = q(".cb-auto");
    this.runBtn = q(".cb-run");
    this.status = q(".cb-status");
    this.count = q(".cb-count");

    this.captureBtn.addEventListener("click", () => void this.capturePair());
    this.autoBtn.addEventListener("click", () => this.toggleAuto());
    this.runBtn.addEventListener("click", () => void this.runCalibration());
    q(".cb-back").addEventListener("click", () => this.refs.onExit());
  }

  /** 画面に入るたびに状態をリセットし、ライブ検出ループを開始する。 */
  reset(): void {
    this.leftBlobs = [];
    this.rightBlobs = [];
    this.setAuto(false);
    this.phase = "search";
    this.lastBothGreen = false;
    this.latestLeft = null;
    this.latestRight = null;
    this.capturing = false;
    this.captureBtn.disabled = false;
    this.updateCount();
    this.status.textContent = "ライブ検出中… ボードを両カメラに映してください。";
    this.clearOverlay(this.refs.leftOverlay);
    this.clearOverlay(this.refs.rightOverlay);
    this.startLoop();
  }

  /** 画面を出るときの後始末（main の exitCalibration から呼ぶ）。 */
  stop(): void {
    this.stopLoop();
    this.setAuto(false);
    this.hideGuide();
  }

  // --- ライブ検出ループ ----------------------------------------------------

  private startLoop(): void {
    if (this.timer !== null) return;
    this.lastDetectAt = 0;
    this.timer = window.setInterval(() => this.tick(), TICK_MS);
  }

  private stopLoop(): void {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
  }

  private tick(): void {
    const now = performance.now();
    // 検出POSTはスロットル（前回完了済み かつ 間隔を空ける）
    if (!this.detecting && now - this.lastDetectAt >= DETECT_INTERVAL_MS) {
      this.lastDetectAt = now;
      void this.runDetect();
    }
    if (this.autoMode) this.driveAuto(now);
  }

  /** 1回分のライブ検出。両オーバーレイに点を描き、緑揃いなら最新ペアを保持。 */
  private async runDetect(): Promise<void> {
    if (this.capturing) return; // 手動撮影中は競合させない
    this.detecting = true;
    try {
      const [lb, rb] = await Promise.all([
        this.grabFrame(this.refs.leftVideo),
        this.grabFrame(this.refs.rightVideo),
      ]);
      const cols = Number(this.cols.value);
      const rows = Number(this.rows.value);
      const det = await calibrateDetect(lb, rb, cols, rows);
      this.drawCorners(this.refs.leftOverlay, this.refs.leftVideo, det.corners_left, det.found_left);
      this.drawCorners(this.refs.rightOverlay, this.refs.rightVideo, det.corners_right, det.found_right);
      this.lastBothGreen = det.found_left && det.found_right;
      if (this.lastBothGreen) {
        this.latestLeft = lb;
        this.latestRight = rb;
      }
    } catch (err) {
      // ライブ検出の失敗は致命ではない。状態だけ落としてログに残す。
      this.lastBothGreen = false;
      logError("calibrate live detect 失敗", { message: (err as Error).message });
    } finally {
      this.detecting = false;
    }
  }

  // --- 自動撮影ステートマシン ----------------------------------------------

  private toggleAuto(): void {
    this.setAuto(!this.autoMode);
  }

  private setAuto(on: boolean): void {
    this.autoMode = on;
    this.autoBtn.textContent = `自動撮影: ${on ? "ON" : "OFF"}`;
    this.autoBtn.classList.toggle("on", on);
    // 自動中は手動ボタンを無効化（取り違え防止）
    this.captureBtn.disabled = on || this.capturing;
    if (on) {
      this.phase = "search";
      this.status.textContent = "自動撮影ON。両カメラで緑が揃うと3秒後に撮影します。";
    } else {
      this.hideGuide();
    }
  }

  private driveAuto(now: number): void {
    switch (this.phase) {
      case "search":
        if (this.lastBothGreen && this.latestLeft && this.latestRight) {
          this.phase = "countdown";
          this.phaseUntil = now + COUNTDOWN_MS;
        } else {
          this.showGuide(
            `ボードを<br>両カメラに映してね<br>${this.leftBlobs.length}/${TARGET_PAIRS}枚`,
            false,
          );
        }
        break;

      case "countdown": {
        if (!this.lastBothGreen) {
          // 構図が崩れたら検索に戻す
          this.phase = "search";
          break;
        }
        const remainMs = this.phaseUntil - now;
        if (remainMs <= 0) {
          this.commitAutoCapture();
          this.phase = "cooldown";
          this.phaseUntil = now + COOLDOWN_MS;
        } else {
          this.showGuide(String(Math.ceil(remainMs / 1000)), true);
        }
        break;
      }

      case "cooldown": {
        const remainMs = this.phaseUntil - now;
        if (remainMs <= 0) {
          this.phase = "search";
        } else {
          const n = this.leftBlobs.length;
          this.showGuide(
            `📸 ${n}/${TARGET_PAIRS}枚<br>角度を変えて<br>${Math.ceil(remainMs / 1000)}`,
            false,
          );
        }
        break;
      }
    }
  }

  /** 自動撮影の確定: 直近で緑が揃ったペアを採用する（検出済みなのでコーナーは確実にある）。 */
  private commitAutoCapture(): void {
    if (!this.latestLeft || !this.latestRight) return;
    this.leftBlobs.push(this.latestLeft);
    this.rightBlobs.push(this.latestRight);
    this.latestLeft = null;
    this.latestRight = null;
    this.lastBothGreen = false; // 次の緑検出を待ってから再カウント
    this.updateCount();
    const n = this.leftBlobs.length;
    logInfo("calibrate 自動撮影", { pairs: n });
    if (n >= TARGET_PAIRS) {
      // 目標到達: 自動撮影を止めて「もう十分」を出しっぱなしにする（上限ではなく止め時の合図）。
      this.finishAuto();
      return;
    }
    const ready = n >= MIN_PAIRS ? "｜いつでも実行可" : "";
    this.status.textContent = `自動撮影: ${n}/${TARGET_PAIRS}組（緑が揃うと続けて撮ります）${ready}`;
  }

  /** 目標枚数に達したので自動撮影を停止し、実行を促す案内を出す。 */
  private finishAuto(): void {
    this.autoMode = false;
    this.autoBtn.textContent = "自動撮影: OFF";
    this.autoBtn.classList.remove("on");
    this.captureBtn.disabled = false;
    this.phase = "search";
    const n = this.leftBlobs.length;
    // 自動撮影OFF中は driveAuto が走らないので、案内は約3秒で自動的に消す（出しっぱなしだと邪魔）。
    this.showGuide(`✅ ${n}枚 集まった！<br>「キャリブ実行」を<br>押してね`, false);
    this.guideHideTimer = window.setTimeout(() => this.hideGuide(), 3000);
    this.status.textContent = `十分集まりました（${n}組）。「キャリブ実行」を押してください。`;
    logInfo("calibrate 目標到達・自動撮影停止", { pairs: n });
  }

  // --- 大きな文字案内（#countdown 流用） -----------------------------------

  private showGuide(html: string, big: boolean): void {
    this.clearGuideHideTimer(); // 新しい案内が出たら、保留中の自動非表示はキャンセル
    const el = this.refs.overlay;
    if (el.innerHTML !== html) el.innerHTML = html;
    el.classList.toggle("guide", !big); // 数字以外は小さめ＆折り返し
    el.classList.remove("hidden");
  }

  private hideGuide(): void {
    this.clearGuideHideTimer();
    const el = this.refs.overlay;
    el.classList.add("hidden");
    el.classList.remove("guide");
    el.textContent = "";
  }

  private clearGuideHideTimer(): void {
    if (this.guideHideTimer !== null) {
      window.clearTimeout(this.guideHideTimer);
      this.guideHideTimer = null;
    }
  }

  // --- 共通ユーティリティ --------------------------------------------------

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

  private drawCorners(
    overlay: HTMLCanvasElement,
    video: HTMLVideoElement,
    corners: number[][],
    ok: boolean,
  ): void {
    const ctx = overlay.getContext("2d");
    if (!ctx) return;
    // 動画と同じ実解像度に揃えてから描く（端での緑点ズレ防止。詳細は overlay.ts）。
    syncOverlaySize(overlay, video);
    const w = overlay.width;
    const h = overlay.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = ok ? "#7CFC00" : "#ff5252";
    // 点の半径は解像度に比例（実解像度に同期したぶん固定pxだと小さく見えるため）。
    const r = Math.max(3, w * 0.01);
    for (const [x, y] of corners) {
      ctx.beginPath();
      ctx.arc(x * w, y * h, r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  /** 手動で1ペア撮影（自動撮影OFF時のフォールバック）。 */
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
      this.drawCorners(this.refs.leftOverlay, this.refs.leftVideo, det.corners_left, det.found_left);
      this.drawCorners(this.refs.rightOverlay, this.refs.rightVideo, det.corners_right, det.found_right);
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
      this.captureBtn.disabled = this.autoMode;
    }
  }

  private async runCalibration(): Promise<void> {
    // 計算中はライブ検出を止める（多数画像のPOSTと競合させない）＆案内を消す。
    this.stopLoop();
    this.setAuto(false);
    this.hideGuide();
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
      // 失敗時は再挑戦できるようライブ検出を再開
      this.startLoop();
    } finally {
      this.captureBtn.disabled = this.autoMode;
      this.updateCount();
    }
  }
}
