// サーバー通信。dev/本番どちらも相対パス（dev は vite proxy、本番は同一オリジン配信）。

import type {
  ExportOptions,
  HealthResponse,
  Point3DFrame,
  ReconstructResponse,
  RecordedClip,
} from "./types";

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
