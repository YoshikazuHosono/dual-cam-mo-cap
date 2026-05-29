"""ステレオキャリブレーションの数理検証（合成投影点・画像非依存）。

既知のカメラ(K,R,T)でチェッカーボードを複数姿勢で2視点に投影 → その対応点から
calibrate_from_points でカメラを復元 → 元の K,R,T に一致し、三角測量も誤差内に戻ることを確認する。
これが通れば「正しくキャリブすれば三角測量は正確」が保証される。
"""

from __future__ import annotations

import cv2
import numpy as np

from app.core.calibration import build_projection_matrix, calibrate_from_points, project_points
from app.core.triangulate import triangulate_points


def _K(width: int, height: int, fov_deg: float) -> np.ndarray:
    fx = (width / 2.0) / np.tan(np.radians(fov_deg) / 2.0)
    return np.array([[fx, 0, width / 2.0], [0, fx, height / 2.0], [0, 0, 1]], dtype=np.float64)


def test_calibration_recovers_cameras_and_triangulates() -> None:
    W, H = 1280, 720
    K = _K(W, H, 60.0)
    # 真の相対外部パラメータ（カメラ1→カメラ2）
    R_true = cv2.Rodrigues(np.array([0.0, np.radians(10.0), 0.0]))[0]
    T_true = np.array([-0.6, 0.0, 0.0], dtype=np.float64).reshape(3, 1)
    P1 = build_projection_matrix(K, np.eye(3), np.zeros(3))
    P2 = build_projection_matrix(K, R_true, T_true)

    # チェッカーボード3D点（9x6内側コーナー, 25mm, 中心原点）
    pc, pr, sq = 9, 6, 0.025
    objp = np.zeros((pc * pr, 3), np.float32)
    objp[:, :2] = np.mgrid[0:pc, 0:pr].T.reshape(-1, 2) * sq
    objp[:, 0] -= objp[:, 0].mean()
    objp[:, 1] -= objp[:, 1].mean()

    rng = np.random.default_rng(0)
    obj_list, il, ir = [], [], []
    for _ in range(18):
        Rb = cv2.Rodrigues(rng.uniform(-0.5, 0.5, 3))[0]
        center = np.array(
            [rng.uniform(-0.3, 0.3), rng.uniform(-0.2, 0.2), rng.uniform(1.2, 2.2)]
        )
        world = (Rb @ objp.T).T + center  # カメラ1座標系
        il.append(project_points(P1, world).astype(np.float32).reshape(-1, 1, 2))
        ir.append(project_points(P2, world).astype(np.float32).reshape(-1, 1, 2))
        obj_list.append(objp.copy())

    calib = calibrate_from_points(obj_list, il, ir, (W, H))

    # 完全な合成データなので再投影誤差はごく小さいはず
    assert calib.rms < 0.5, f"RMS が大きい: {calib.rms}"
    # 内部パラメータ（焦点距離）が真値に近い
    assert abs(calib.K1[0, 0] - K[0, 0]) / K[0, 0] < 0.02
    # 外部パラメータが真値に近い
    assert np.allclose(calib.R, R_true, atol=1e-2)
    assert np.allclose(calib.T.reshape(3), T_true.reshape(3), atol=2e-2)

    # エンドツーエンド: 真カメラで投影 → 復元カメラで三角測量 → 元の点に戻る
    pts = np.array([[0.1, -0.1, 1.6], [-0.2, 0.15, 1.8], [0.0, 0.0, 1.4]])
    q1 = project_points(P1, pts)
    q2 = project_points(P2, pts)
    rec = triangulate_points(calib.P1, calib.P2, q1, q2)
    err = np.linalg.norm(rec - pts, axis=1)
    assert err.max() < 5e-3, f"三角測量誤差が大きい: {err.max()} m"
