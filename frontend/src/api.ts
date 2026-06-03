// サーバー通信。dev/本番どちらも相対パス（dev は vite proxy、本番は同一オリジン配信）。

import type {
  ExportOptions,
  HealthResponse,
  Point3DFrame,
  ReconstructResponse,
  RecordedClip,
} from "./types";
import type { BoneMap } from "./avatar/boneMap";

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${path} が失敗 (${res.status}): ${detail}`);
  }
  return (await res.json()) as T;
}

export async function getHealth(): Promise<HealthResponse> {
  const res = await fetch("/health");
  if (!res.ok) throw new Error(`/health が失敗 (${res.status})`);
  return (await res.json()) as HealthResponse;
}

/** 2視点ランドマーク列 → 3D関節列。 */
export async function reconstruct(clip: RecordedClip): Promise<ReconstructResponse> {
  return postJson<ReconstructResponse>("/reconstruct", clip);
}

/** 3D関節列 → FBX（Blobで受け取り、呼び出し側でダウンロードさせる）。 */
export async function exportFbx(
  fps: number,
  frames: Point3DFrame[],
  options: ExportOptions,
): Promise<Blob> {
  const res = await fetch("/export/fbx", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ fps, frames, options }),
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`/export/fbx が失敗 (${res.status}): ${detail}`);
  }
  return await res.blob();
}

/**
 * 撮影モーションを利用者のモデルに焼き込んだキャラ入りFBX（Stage 2）。
 * モデルファイル＋動き・骨対応(BoneMap)を multipart で送り、FBX を Blob で受け取る。
 */
export async function exportRetargetFbx(
  fps: number,
  frames: Point3DFrame[],
  options: ExportOptions,
  boneMap: BoneMap,
  model: File,
): Promise<Blob> {
  const fd = new FormData();
  fd.append("model", model, model.name);
  fd.append(
    "payload",
    JSON.stringify({ fps, frames, options, bone_map: boneMap.bindings }),
  );
  const res = await fetch("/export/retarget_fbx", { method: "POST", body: fd });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`/export/retarget_fbx が失敗 (${res.status}): ${detail}`);
  }
  return await res.blob();
}

/** Blob をブラウザのダウンロードとして保存させる。 */
export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export interface DetectResult {
  found_left: boolean;
  found_right: boolean;
  corners_left: number[][]; // 正規化座標 [[x,y],...]
  corners_right: number[][];
}

/** 1ペアの画像でチェッカーボード検出可否を確認（撮影中フィードバック）。 */
export async function calibrateDetect(
  left: Blob,
  right: Blob,
  cols: number,
  rows: number,
): Promise<DetectResult> {
  const fd = new FormData();
  fd.append("left", left, "l.jpg");
  fd.append("right", right, "r.jpg");
  fd.append("pattern_cols", String(cols));
  fd.append("pattern_rows", String(rows));
  const res = await fetch("/calibrate/detect", { method: "POST", body: fd });
  if (!res.ok) throw new Error(`/calibrate/detect (${res.status}): ${await res.text()}`);
  return (await res.json()) as DetectResult;
}

/** 収集したペア群でステレオキャリブレーションを実行・保存。RMS(px)を返す。 */
export async function calibrateRun(
  lefts: Blob[],
  rights: Blob[],
  cols: number,
  rows: number,
  squareMm: number,
): Promise<{ rms_px: number; image_size: number[] }> {
  const fd = new FormData();
  lefts.forEach((b, i) => fd.append("left", b, `l${i}.jpg`));
  rights.forEach((b, i) => fd.append("right", b, `r${i}.jpg`));
  fd.append("pattern_cols", String(cols));
  fd.append("pattern_rows", String(rows));
  fd.append("square_mm", String(squareMm));
  const res = await fetch("/calibrate", { method: "POST", body: fd });
  if (!res.ok) throw new Error(`/calibrate (${res.status}): ${await res.text()}`);
  return (await res.json()) as { rms_px: number; image_size: number[] };
}
