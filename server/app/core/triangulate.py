"""ステレオ三角測量モジュール。

2視点の2Dランドマーク列（MediaPipe Pose の正規化座標）と、各カメラの射影行列から、
毎フレームの3D関節座標（カメラ1基準・メートル単位）を復元する。

中核は cv2.triangulatePoints のラッパ `triangulate_points`。
その上に「正規化→ピクセル変換」「欠損フレームの時間補間」「移動平均スムージング」を重ねた
高レベル関数 `reconstruct_sequence` を用意する。

座標系: 出力はカメラ1のOpenCV座標系（+X右, +Y下, +Z前方）。
上下軸の入れ替え（Yアップ化）など3D制作向けの変換は skeleton.py 側で行う。
"""

from __future__ import annotations

from typing import Sequence

import cv2
import numpy as np
from numpy.typing import NDArray

# MediaPipe Pose のランドマーク点数
NUM_LANDMARKS = 33


def triangulate_points(
    P1: NDArray[np.float64],
    P2: NDArray[np.float64],
    pts1: NDArray[np.float64],
    pts2: NDArray[np.float64],
) -> NDArray[np.float64]:
    """2視点の対応点（ピクセル座標）から3D点を線形三角測量で復元する。

    Args:
        P1: カメラ1の射影行列 (3, 4)。
        P2: カメラ2の射影行列 (3, 4)。
        pts1: カメラ1のピクセル座標 (N, 2)。
        pts2: カメラ2のピクセル座標 (N, 2)。pts1 と同順・同数。

    Returns:
        復元した3D点 (N, 3)。P1 が表すカメラの座標系。
    """
    P1 = np.asarray(P1, dtype=np.float64)
    P2 = np.asarray(P2, dtype=np.float64)
    pts1 = np.asarray(pts1, dtype=np.float64).reshape(-1, 2)
    pts2 = np.asarray(pts2, dtype=np.float64).reshape(-1, 2)
    if pts1.shape != pts2.shape:
        raise ValueError(f"pts1 と pts2 の形状が一致しません: {pts1.shape} vs {pts2.shape}")

    # cv2.triangulatePoints は (2, N) を要求し、同次座標 (4, N) を返す
    points_h = cv2.triangulatePoints(P1, P2, pts1.T, pts2.T)
    # w で割って非同次の (N, 3) に戻す
    points_3d = (points_h[:3] / points_h[3]).T
    return np.ascontiguousarray(points_3d, dtype=np.float64)


def _frames_to_pixel_array(
    frames: Sequence[dict],
    width: int,
    height: int,
    num_landmarks: int = NUM_LANDMARKS,
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """フレーム列（1視点）を (T, J, 2) のピクセル座標配列と (T, J) の visibility 配列に変換する。

    欠損（ランドマーク数不足・フレーム自体が空）は NaN / 0.0 で埋める。
    """
    t_len = len(frames)
    px = np.full((t_len, num_landmarks, 2), np.nan, dtype=np.float64)
    vis = np.zeros((t_len, num_landmarks), dtype=np.float64)

    for ti, frame in enumerate(frames):
        landmarks = frame.get("landmarks") or []
        for ji in range(min(num_landmarks, len(landmarks))):
            lm = landmarks[ji]
            x = lm.get("x")
            y = lm.get("y")
            if x is None or y is None:
                continue
            # MediaPipe は 0..1 正規化座標。ピクセルへ展開する。
            px[ti, ji, 0] = float(x) * width
            px[ti, ji, 1] = float(y) * height
            vis[ti, ji] = float(lm.get("visibility", 1.0))
    return px, vis


def _interpolate_nan_along_time(arr: NDArray[np.float64]) -> NDArray[np.float64]:
    """(T, ...) 配列の NaN を時間方向（axis=0）に線形補間で埋める。

    端の NaN は最近傍の有効値で外挿（np.interp の既定挙動）。
    あるチャンネルが全フレームで NaN の場合は 0.0 のままにする。
    """
    out = arr.copy()
    flat = out.reshape(out.shape[0], -1)  # (T, C)
    t_idx = np.arange(flat.shape[0])
    for c in range(flat.shape[1]):
        col = flat[:, c]
        valid = ~np.isnan(col)
        if valid.all():
            continue
        if not valid.any():
            col[:] = 0.0  # 全欠損: 無害なプレースホルダ
            continue
        col[~valid] = np.interp(t_idx[~valid], t_idx[valid], col[valid])
    return flat.reshape(out.shape)


def _moving_average(arr: NDArray[np.float64], window: int) -> NDArray[np.float64]:
    """(T, ...) 配列を時間方向に移動平均でスムージングする（端は縮小窓）。

    window<=1 のときは何もしない。後方互換のため残置（既定経路は one_euro_filter）。
    """
    if window <= 1 or arr.shape[0] <= 2:
        return arr
    t_len = arr.shape[0]
    half = window // 2
    out = np.empty_like(arr)
    for t in range(t_len):
        lo = max(0, t - half)
        hi = min(t_len, t + half + 1)
        out[t] = arr[lo:hi].mean(axis=0)
    return out


def one_euro_filter(
    arr: NDArray[np.float64],
    fps: float,
    *,
    min_cutoff: float = 1.0,
    beta: float = 0.5,
    d_cutoff: float = 1.0,
) -> NDArray[np.float64]:
    """(T, ...) 配列を時間方向に One Euro Filter で平滑化する（チャンネル独立）。

    移動平均と違い、ゆっくりした動き（=ジッタ）は強く平滑しつつ、素早い動きには追従して
    ラグを抑える適応的ローパス。カットオフ周波数を速度に応じて上げるのが肝。
    参考: Casiez et al., "1€ Filter" (CHI 2012)。

    Args:
        arr: (T, ...) 時系列。axis=0 が時間。
        fps: フレームレート。dt=1/fps を時間刻みに使う。
        min_cutoff: 最小カットオフ[Hz]。小さいほど静止時のジッタを強く除去（ラグ増）。
        beta: 速度に対するカットオフの増分。大きいほど速い動きへの追従が良くラグが減る。
        d_cutoff: 速度推定のローパスのカットオフ[Hz]。
    """
    a = np.asarray(arr, dtype=np.float64)
    t_len = a.shape[0]
    if t_len <= 2 or fps <= 0:
        return a
    dt = 1.0 / float(fps)

    def _alpha(cutoff):  # type: ignore[no-untyped-def]
        # ローパスの平滑係数 alpha = 1/(1 + tau/dt), tau = 1/(2π·cutoff)
        tau = 1.0 / (2.0 * np.pi * np.asarray(cutoff, dtype=np.float64))
        return 1.0 / (1.0 + tau / dt)

    out = np.empty_like(a)
    out[0] = a[0]
    x_prev = a[0].copy()
    dx_prev = np.zeros_like(a[0])
    alpha_d = _alpha(d_cutoff)  # スカラ
    for t in range(1, t_len):
        x = a[t]
        dx = (x - x_prev) / dt
        edx = alpha_d * dx + (1.0 - alpha_d) * dx_prev  # 速度のローパス
        cutoff = min_cutoff + beta * np.abs(edx)  # 速いほどカットオフを上げる
        alpha_x = _alpha(cutoff)  # チャンネルごとの係数
        x_hat = alpha_x * x + (1.0 - alpha_x) * x_prev
        out[t] = x_hat
        x_prev = x_hat
        dx_prev = edx
    return out


def reject_velocity_spikes(
    points_3d: NDArray[np.float64],
    *,
    k: float = 6.0,
    min_threshold_m: float = 0.05,
) -> NDArray[np.float64]:
    """関節ごとにフレーム間変位が頑健閾値を超える「飛び」を外れ値として時間補間で置換する。

    背面時の左右ランドマーク入替や検出失敗で関節が瞬間的に飛ぶ現象（360°回転で顕著）を抑える。
    各関節の変位ノルムについて 中央値 + k·1.4826·MAD を閾値にし、超えたフレームの該当関節だけを
    NaN→時間補間し直す。閾値には下限 min_threshold_m[m] を設け、微小モーション時の過剰除去を防ぐ。
    速い連続モーションは中央値自体が上がるため過剰に削られない（孤立した外れ値のみ除去）。
    """
    pts = np.asarray(points_3d, dtype=np.float64)
    if pts.ndim != 3 or pts.shape[0] <= 3:
        return pts
    out = pts.copy()
    disp = np.linalg.norm(np.diff(out, axis=0), axis=2)  # (T-1, J) フレーム間変位ノルム
    for j in range(out.shape[1]):
        d = disp[:, j]
        med = float(np.median(d))
        mad = float(np.median(np.abs(d - med)))
        thr = max(med + k * 1.4826 * mad, min_threshold_m)
        bad = np.where(d > thr)[0] + 1  # 異常な遷移の到達フレームを外れ値とみなす
        if bad.size:
            out[bad, j] = np.nan
    return _interpolate_nan_along_time(out)


def reconstruct_sequence(
    left_frames: Sequence[dict],
    right_frames: Sequence[dict],
    P1: NDArray[np.float64],
    P2: NDArray[np.float64],
    image_size: tuple[int, int],
    *,
    fps: float = 30.0,
    smoothing_window: int = 5,
    visibility_threshold: float = 0.3,
    num_landmarks: int = NUM_LANDMARKS,
) -> NDArray[np.float64]:
    """2視点のランドマーク列を3D関節列に復元する高レベル関数。

    Args:
        left_frames / right_frames: 各視点のフレーム列。要素は
            {"t": float, "landmarks": [{"x","y","z","visibility"}, ...]}。
        P1, P2: 左右カメラの射影行列 (3,4)。
        image_size: (width, height)。左右で共通とみなす（webカメラ2台は通常同解像度）。
            ※左右で解像度が異なる構成は今後対応(TODO)。
        fps: フレームレート。One Euro Filter の時間刻みに使う。
        smoothing_window: 平滑のON/OFFゲート（>1 で One Euro Filter を適用, 1以下で無効）。
            ※実体は移動平均から One Euro へ置換済み。リクエスト契約を壊さないため名前は据え置き。
        visibility_threshold: この値未満の点は信頼できないとみなし時間補間で置換する。

    Returns:
        (T, num_landmarks, 3) の3D点列。T は左右フレーム数の短い方。
    """
    t_len = min(len(left_frames), len(right_frames))
    if t_len == 0:
        return np.zeros((0, num_landmarks, 3), dtype=np.float64)

    width, height = image_size
    left_px, left_vis = _frames_to_pixel_array(left_frames[:t_len], width, height, num_landmarks)
    right_px, right_vis = _frames_to_pixel_array(right_frames[:t_len], width, height, num_landmarks)

    # cv2 に NaN を渡さないよう、まず正規化座標段階で時間補間して欠損を埋める
    left_px = _interpolate_nan_along_time(left_px)
    right_px = _interpolate_nan_along_time(right_px)

    # 信頼度マスク: どちらかの視点で visibility が低い点は「後で補間し直す」対象
    low_conf = (left_vis < visibility_threshold) | (right_vis < visibility_threshold)

    points_3d = np.empty((t_len, num_landmarks, 3), dtype=np.float64)
    for t in range(t_len):
        points_3d[t] = triangulate_points(P1, P2, left_px[t], right_px[t])

    # 低信頼な点は一旦 NaN にして時間補間で置き換える（外れ値の暴れを抑える）
    points_3d[low_conf] = np.nan
    points_3d = _interpolate_nan_along_time(points_3d)

    # 後処理（smoothing_window>1 を「後処理ON」のゲートに流用。1以下は生データのまま返す）
    if smoothing_window > 1:
        # 背面時のL/R入替・検出失敗による関節の飛びを外れ値除去（360°回転対策）
        points_3d = reject_velocity_spikes(points_3d)
        # ジッタ除去: One Euro Filter
        points_3d = one_euro_filter(points_3d, fps)
    return points_3d
