// サーバーとの契約に対応する共有型（server/app/models.py と一致させること）。

export interface Landmark {
  x: number; // 0..1 正規化
  y: number; // 0..1 正規化
  z: number;
  visibility: number;
}

export interface Frame {
  t: number; // 秒
  landmarks: Landmark[];
}

/** 録画した2視点クリップ。/reconstruct へそのまま送れる形。 */
export interface RecordedClip {
  fps: number;
  left: Frame[];
  right: Frame[];
}

export interface Point3DFrame {
  t: number;
  points: number[][]; // [[x,y,z], ...]
}

export interface ReconstructResponse {
  fps: number;
  joints: string[];
  frames: Point3DFrame[];
}

export type UpAxis = "Y" | "Z";

export interface ExportOptions {
  scale: number;
  up_axis: UpAxis;
  fps?: number;
  level_ground?: boolean; // 床の傾き（前傾・斜め）の自動補正。既定 true
}

export interface HealthResponse {
  status: string;
  blender_path: string | null;
  has_calibration: boolean;
  calibration_rms: number | null;
  version: string;
}
