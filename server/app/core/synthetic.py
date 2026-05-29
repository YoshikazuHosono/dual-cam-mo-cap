"""合成モーション生成（実機カメラが無い環境でE2Eを回すため）。

役割:
- ざっくり人型の3D立ちポーズ(33関節)を定義し、腕振り＋上下バウンドの簡単なモーションを作る。
- それを合成ステレオリグの2視点に投影し、MediaPipe互換の正規化ランドマーク列に変換する。

これにより `reconstruct → skeleton → build_fbx` の全経路を、カメラ無しで検証できる。
出力ランドマークは server が受け取る形式（{"t", "landmarks":[{x,y,z,visibility}]}）に一致する。
座標系は skeleton/triangulate と同じ OpenCV カメラ系 (+X右,+Y下,+Z前)。
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from .calibration import StereoCalibration, make_synthetic_calibration, project_points
from .skeleton import MEDIAPIPE_POSE_NAMES

# 立ちポーズの基準位置（カメラ座標, メートル, y下向き, 人物は z≈3m 前方）。
# 値は人体比率のざっくり近似。腕は下ろした状態を基準とし、モーションで上げ下げする。
_BASE_POSE: dict[str, tuple[float, float, float]] = {
    "nose": (0.00, -0.72, 3.02),
    "left_eye_inner": (0.03, -0.74, 3.02),
    "left_eye": (0.05, -0.74, 3.02),
    "left_eye_outer": (0.07, -0.74, 3.02),
    "right_eye_inner": (-0.03, -0.74, 3.02),
    "right_eye": (-0.05, -0.74, 3.02),
    "right_eye_outer": (-0.07, -0.74, 3.02),
    "left_ear": (0.09, -0.72, 2.99),
    "right_ear": (-0.09, -0.72, 2.99),
    "mouth_left": (0.03, -0.68, 3.02),
    "mouth_right": (-0.03, -0.68, 3.02),
    "left_shoulder": (0.18, -0.52, 3.00),
    "right_shoulder": (-0.18, -0.52, 3.00),
    "left_elbow": (0.23, -0.26, 3.00),
    "right_elbow": (-0.23, -0.26, 3.00),
    "left_wrist": (0.25, 0.00, 3.00),
    "right_wrist": (-0.25, 0.00, 3.00),
    "left_pinky": (0.27, 0.06, 3.00),
    "right_pinky": (-0.27, 0.06, 3.00),
    "left_index": (0.27, 0.07, 3.02),
    "right_index": (-0.27, 0.07, 3.02),
    "left_thumb": (0.24, 0.05, 3.02),
    "right_thumb": (-0.24, 0.05, 3.02),
    "left_hip": (0.10, 0.00, 3.00),
    "right_hip": (-0.10, 0.00, 3.00),
    "left_knee": (0.11, 0.45, 3.00),
    "right_knee": (-0.11, 0.45, 3.00),
    "left_ankle": (0.11, 0.88, 3.00),
    "right_ankle": (-0.11, 0.88, 3.00),
    "left_heel": (0.11, 0.92, 2.95),
    "right_heel": (-0.11, 0.92, 2.95),
    "left_foot_index": (0.11, 0.90, 3.12),
    "right_foot_index": (-0.11, 0.90, 3.12),
}

# 腕を上げたときの目標位置（肘・手首・指）。alpha=1 でこの姿勢へ補間。
_ARMS_UP: dict[str, tuple[float, float, float]] = {
    "left_elbow": (0.30, -0.55, 3.05),
    "right_elbow": (-0.30, -0.55, 3.05),
    "left_wrist": (0.34, -0.80, 3.08),
    "right_wrist": (-0.34, -0.80, 3.08),
    "left_pinky": (0.36, -0.86, 3.08),
    "right_pinky": (-0.36, -0.86, 3.08),
    "left_index": (0.36, -0.87, 3.10),
    "right_index": (-0.36, -0.87, 3.10),
    "left_thumb": (0.33, -0.84, 3.10),
    "right_thumb": (-0.33, -0.84, 3.10),
}


def synthesize_pose_motion(num_frames: int = 90, fps: float = 30.0) -> NDArray[np.float64]:
    """腕振り＋上下バウンドの合成モーション (T,33,3) を作る（カメラ座標系）。"""
    names = MEDIAPIPE_POSE_NAMES
    base = np.array([_BASE_POSE[n] for n in names], dtype=np.float64)  # (33,3)

    out = np.empty((num_frames, 33, 3), dtype=np.float64)
    for t in range(num_frames):
        time = t / fps if fps else float(t)
        # 腕上げ alpha: 0→1→0 をなめらかに往復（周期2秒）
        alpha = 0.5 * (1.0 - np.cos(2.0 * np.pi * 0.5 * time))
        # 上下バウンド（周期 ~1.25秒, 振幅3cm）。y は下向きなのでそのまま足す。
        bob = 0.03 * np.sin(2.0 * np.pi * 0.8 * time)

        pose = base.copy()
        for jname, up_xyz in _ARMS_UP.items():
            j = names.index(jname)
            pose[j] = (1.0 - alpha) * base[j] + alpha * np.array(up_xyz)
        pose[:, 1] += bob  # 全身を上下に
        out[t] = pose
    return out


def motion_to_landmark_frames(
    points_3d: NDArray[np.float64],
    calib: StereoCalibration,
    fps: float = 30.0,
) -> tuple[list[dict], list[dict]]:
    """(T,33,3) を合成リグの2視点に投影し、左右のランドマークフレーム列に変換する。"""
    points_3d = np.asarray(points_3d, dtype=np.float64)
    width, height = calib.image_size
    left_frames: list[dict] = []
    right_frames: list[dict] = []

    for t in range(points_3d.shape[0]):
        px_l = project_points(calib.P1, points_3d[t])  # (33,2) ピクセル
        px_r = project_points(calib.P2, points_3d[t])
        t_sec = t / fps if fps else float(t)
        left_frames.append(_pixels_to_frame(px_l, width, height, t_sec))
        right_frames.append(_pixels_to_frame(px_r, width, height, t_sec))
    return left_frames, right_frames


def _pixels_to_frame(px: NDArray[np.float64], width: int, height: int, t_sec: float) -> dict:
    """ピクセル座標(33,2) → 正規化ランドマークフレーム dict。"""
    landmarks = [
        {
            "x": float(px[j, 0] / width),
            "y": float(px[j, 1] / height),
            "z": 0.0,  # 合成では深度ヒントは未使用
            "visibility": 1.0,
        }
        for j in range(px.shape[0])
    ]
    return {"t": float(t_sec), "landmarks": landmarks}


def make_dummy_reconstruct_request(num_frames: int = 90, fps: float = 30.0) -> dict:
    """ダミーの /reconstruct リクエスト本体（{fps,left,right}）を生成する。"""
    calib = make_synthetic_calibration()
    motion = synthesize_pose_motion(num_frames=num_frames, fps=fps)
    left, right = motion_to_landmark_frames(motion, calib, fps=fps)
    return {"fps": fps, "left": left, "right": right}
