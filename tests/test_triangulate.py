"""三角測量コアの検証（合成データ・実機/Blender不要）。"""

from __future__ import annotations

import numpy as np

from app.core.calibration import make_synthetic_calibration, project_points
from app.core.synthetic import (
    make_dummy_reconstruct_request,
    motion_to_landmark_frames,
    synthesize_pose_motion,
)
from app.core.triangulate import reconstruct_sequence, triangulate_points


def test_triangulate_roundtrip_recovers_points() -> None:
    """投影→三角測量で元の3D点が誤差内に戻る（非自明な R を含むリグ）。"""
    calib = make_synthetic_calibration(convergence_deg=8.0)
    rng = np.random.default_rng(0)
    n = 60
    pts = np.column_stack(
        [
            rng.uniform(-0.8, 0.8, n),
            rng.uniform(-1.0, 1.0, n),
            rng.uniform(2.0, 4.0, n),  # カメラ前方
        ]
    )
    p1 = project_points(calib.P1, pts)
    p2 = project_points(calib.P2, pts)
    rec = triangulate_points(calib.P1, calib.P2, p1, p2)
    err = np.linalg.norm(rec - pts, axis=1)
    assert err.max() < 1e-6, f"再投影誤差が大きい: max={err.max()}"


def test_parallel_stereo_also_recovers() -> None:
    """平行ステレオ(R=I)でも復元できる。"""
    calib = make_synthetic_calibration(convergence_deg=0.0)
    pts = np.array([[0.0, 0.0, 3.0], [0.3, -0.2, 2.5], [-0.4, 0.5, 3.5]])
    p1 = project_points(calib.P1, pts)
    p2 = project_points(calib.P2, pts)
    rec = triangulate_points(calib.P1, calib.P2, p1, p2)
    assert np.allclose(rec, pts, atol=1e-6)


def test_reconstruct_sequence_recovers_motion() -> None:
    """正規化ランドマーク列 → reconstruct で合成モーションを誤差内に復元する。"""
    calib = make_synthetic_calibration()
    motion = synthesize_pose_motion(num_frames=40, fps=30.0)  # (40,33,3)
    left, right = motion_to_landmark_frames(motion, calib, fps=30.0)

    # スムージング無し・全点高visibilityなので、ほぼ完全一致するはず
    rec = reconstruct_sequence(
        left, right, calib.P1, calib.P2, calib.image_size, smoothing_window=1
    )
    assert rec.shape == motion.shape
    err = np.linalg.norm(rec - motion, axis=2)  # (T,33)
    assert err.max() < 1e-3, f"復元誤差が大きい: max={err.max()}"


def test_reconstruct_handles_missing_landmarks() -> None:
    """一部フレームのランドマーク欠損があっても落ちず、形状を保つ。"""
    calib = make_synthetic_calibration()
    motion = synthesize_pose_motion(num_frames=20, fps=30.0)
    left, right = motion_to_landmark_frames(motion, calib, fps=30.0)
    # 5フレーム目のランドマークを空に（検出ミスを模擬）
    left[5]["landmarks"] = []
    rec = reconstruct_sequence(
        left, right, calib.P1, calib.P2, calib.image_size, smoothing_window=3
    )
    assert rec.shape == motion.shape
    assert np.isfinite(rec).all(), "NaN/Inf が残っている"


def test_dummy_request_shape() -> None:
    """ダミーリクエスト生成のスモークテスト。"""
    req = make_dummy_reconstruct_request(num_frames=15, fps=30.0)
    assert req["fps"] == 30.0
    assert len(req["left"]) == len(req["right"]) == 15
    assert len(req["left"][0]["landmarks"]) == 33
