"""ステレオキャリブレーションモジュール。

役割:
- チェッカーボード画像群から各カメラの内部パラメータと2台の外部パラメータを推定する
  （cv2.calibrateCamera → cv2.stereoCalibrate）。
- 推定結果（K, dist, R, T）と派生する射影行列 P1, P2 を JSON で保存/読込する。
- 実機カメラが無い環境でも全経路を回せるよう、合成ステレオリグを生成する
  （テスト・ダミーデータ経路が単一の実装を共有するため、ここに置く）。

座標系は OpenCV 準拠（+X右, +Y下, +Z前方）。カメラ1を世界座標の原点とし、
P1 = K1·[I|0]、P2 = K2·[R|T] で射影行列を構成する。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from numpy.typing import NDArray


def build_projection_matrix(
    K: NDArray[np.float64], R: NDArray[np.float64], t: NDArray[np.float64]
) -> NDArray[np.float64]:
    """内部行列 K(3,3) と外部 R(3,3), t(3,) から射影行列 P=K[R|t] (3,4) を作る。"""
    K = np.asarray(K, dtype=np.float64).reshape(3, 3)
    R = np.asarray(R, dtype=np.float64).reshape(3, 3)
    t = np.asarray(t, dtype=np.float64).reshape(3, 1)
    return K @ np.hstack([R, t])


def project_points(P: NDArray[np.float64], pts3d: NDArray[np.float64]) -> NDArray[np.float64]:
    """3D点 (N,3) を射影行列 P(3,4) でピクセル座標 (N,2) に投影する（合成データ生成用）。"""
    pts3d = np.asarray(pts3d, dtype=np.float64).reshape(-1, 3)
    homo = np.hstack([pts3d, np.ones((pts3d.shape[0], 1))])  # (N,4)
    proj = homo @ np.asarray(P, dtype=np.float64).T  # (N,3)
    return proj[:, :2] / proj[:, 2:3]


@dataclass
class StereoCalibration:
    """ステレオキャリブレーション結果。カメラ1を原点とする。"""

    image_size: tuple[int, int]  # (width, height)
    K1: NDArray[np.float64]
    dist1: NDArray[np.float64]
    K2: NDArray[np.float64]
    dist2: NDArray[np.float64]
    R: NDArray[np.float64]  # カメラ1→カメラ2 の回転
    T: NDArray[np.float64]  # カメラ1→カメラ2 の並進
    rms: float = 0.0  # ステレオ再投影誤差(px)。小さいほど良い（目安<1.0）

    @property
    def P1(self) -> NDArray[np.float64]:
        """カメラ1の射影行列 K1·[I|0]。"""
        return build_projection_matrix(self.K1, np.eye(3), np.zeros(3))

    @property
    def P2(self) -> NDArray[np.float64]:
        """カメラ2の射影行列 K2·[R|T]。"""
        return build_projection_matrix(self.K2, self.R, self.T)

    def to_dict(self) -> dict:
        return {
            "image_size": [int(self.image_size[0]), int(self.image_size[1])],
            "K1": self.K1.tolist(),
            "dist1": self.dist1.tolist(),
            "K2": self.K2.tolist(),
            "dist2": self.dist2.tolist(),
            "R": self.R.tolist(),
            "T": self.T.reshape(3).tolist(),
            "rms": float(self.rms),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "StereoCalibration":
        return cls(
            image_size=(int(d["image_size"][0]), int(d["image_size"][1])),
            K1=np.array(d["K1"], dtype=np.float64),
            dist1=np.array(d["dist1"], dtype=np.float64),
            K2=np.array(d["K2"], dtype=np.float64),
            dist2=np.array(d["dist2"], dtype=np.float64),
            R=np.array(d["R"], dtype=np.float64),
            T=np.array(d["T"], dtype=np.float64).reshape(3, 1),
            rms=float(d.get("rms", 0.0)),
        )

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "StereoCalibration":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _intrinsics_from_fov(image_size: tuple[int, int], fov_deg: float) -> NDArray[np.float64]:
    """水平画角(度)と画像サイズから素朴な内部行列 K を作る（合成用）。"""
    width, height = image_size
    fx = (width / 2.0) / np.tan(np.radians(fov_deg) / 2.0)
    fy = fx  # 正方ピクセル仮定
    cx, cy = width / 2.0, height / 2.0
    return np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]], dtype=np.float64)


def make_synthetic_calibration(
    image_size: tuple[int, int] = (1280, 720),
    baseline_m: float = 0.6,
    fov_deg: float = 60.0,
    convergence_deg: float = 8.0,
) -> StereoCalibration:
    """合成ステレオリグを作る（実機キャリブレ無しでも全経路を回すため）。

    カメラ1を原点・正面向き、カメラ2を右に baseline_m ずらし、
    Y軸（鉛直）まわりに convergence_deg だけ内側へトーインさせる現実的な構成。

    Args:
        image_size: (width, height)。
        baseline_m: 2台の間隔[m]。
        fov_deg: 水平画角[度]。
        convergence_deg: カメラ2の内向き回転[度]（0なら平行ステレオ）。
    """
    K = _intrinsics_from_fov(image_size, fov_deg)
    dist = np.zeros(5, dtype=np.float64)  # 合成なので歪み無し

    # カメラ2中心（カメラ1座標系）。右に baseline。
    c2 = np.array([baseline_m, 0.0, 0.0], dtype=np.float64)
    # Y軸まわりに内向き回転（右側カメラを左へ振る）
    theta = np.radians(convergence_deg)
    R = np.array(
        [
            [np.cos(theta), 0.0, np.sin(theta)],
            [0.0, 1.0, 0.0],
            [-np.sin(theta), 0.0, np.cos(theta)],
        ],
        dtype=np.float64,
    )
    # 世界(カメラ1)→カメラ2: X_c2 = R(X - c2) = R·X + T,  T = -R·c2
    T = (-R @ c2).reshape(3, 1)
    return StereoCalibration(
        image_size=image_size, K1=K, dist1=dist, K2=K.copy(), dist2=dist.copy(), R=R, T=T, rms=0.0
    )


def find_checkerboard_corners(
    images: list[NDArray[np.uint8]],
    pattern_size: tuple[int, int],
) -> tuple[list[NDArray[np.float32]], list[int]]:
    """画像群からチェッカーボードの内部コーナーを検出する。

    Args:
        images: グレースケール or BGR 画像のリスト。
        pattern_size: (列, 行) の内部コーナー数。例: (9, 6)。

    Returns:
        (検出コーナー列, 検出に成功した画像インデックス列)。
        コーナーは cornerSubPix で精緻化済み (N,1,2) float32。
    """
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
    corners_list: list[NDArray[np.float32]] = []
    used: list[int] = []
    for idx, img in enumerate(images):
        gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        found, corners = cv2.findChessboardCorners(gray, pattern_size)
        if not found:
            continue
        corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
        corners_list.append(corners)
        used.append(idx)
    return corners_list, used


def calibrate_from_points(
    object_points: list[NDArray[np.float32]],
    img_points_l: list[NDArray[np.float32]],
    img_points_r: list[NDArray[np.float32]],
    image_size: tuple[int, int],
) -> StereoCalibration:
    """検出済みの対応点群からステレオキャリブレーションを計算する（画像非依存）。

    画像検出(findChessboardCorners)と数値計算を分離しておくことで、合成投影点による
    数理検証（テスト）が画像レンダリング無しで行える。距離単位はメートル。
    """
    if len(object_points) < 3:
        raise ValueError(f"有効なビューが不足しています（{len(object_points)}）。")
    # 各カメラ単体の内部パラメータ
    _, K1, d1, _, _ = cv2.calibrateCamera(object_points, img_points_l, image_size, None, None)
    _, K2, d2, _, _ = cv2.calibrateCamera(object_points, img_points_r, image_size, None, None)
    # 内部を固定して外部(R,T)を推定
    rms, K1, d1, K2, d2, R, T, _, _ = cv2.stereoCalibrate(
        object_points,
        img_points_l,
        img_points_r,
        K1,
        d1,
        K2,
        d2,
        image_size,
        flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=(cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 100, 1e-5),
    )
    return StereoCalibration(
        image_size=image_size, K1=K1, dist1=d1, K2=K2, dist2=d2, R=R, T=T, rms=float(rms)
    )


def find_board_corners(
    gray: NDArray[np.uint8], pattern_size: tuple[int, int]
) -> NDArray[np.float32] | None:
    """グレースケール画像からチェッカーボードの内側コーナーを検出する（頑丈版）。

    照明・歪みに強い findChessboardCornersSB を優先し、失敗時に従来法へフォールバックする。
    返り値は (N,1,2) float32、未検出なら None。
    """
    # 1) SB（sector-based）: 部分的な照明ムラやボケに強い。サブピクセル精度込み。
    found, corners = cv2.findChessboardCornersSB(
        gray,
        pattern_size,
        flags=cv2.CALIB_CB_NORMALIZE_IMAGE + cv2.CALIB_CB_EXHAUSTIVE + cv2.CALIB_CB_ACCURACY,
    )
    if found:
        return corners.astype(np.float32)
    # 2) 従来法フォールバック
    found, corners = cv2.findChessboardCorners(
        gray, pattern_size, flags=cv2.CALIB_CB_ADAPTIVE_THRESH + cv2.CALIB_CB_NORMALIZE_IMAGE
    )
    if found:
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 1e-3)
        corners = cv2.cornerSubPix(gray, corners, (11, 11), (-1, -1), criteria)
        return corners.astype(np.float32)
    return None


def stereo_calibrate(
    left_images: list[NDArray[np.uint8]],
    right_images: list[NDArray[np.uint8]],
    pattern_size: tuple[int, int] = (9, 6),
    square_size_mm: float = 25.0,
) -> StereoCalibration:
    """チェッカーボード画像ペア群からステレオキャリブレーションを行う。

    左右で同時にコーナーが検出できたペアだけを採用する。距離単位はメートル
    （square_size_mm を m に変換して使うので、復元される3D点もメートルになる）。
    """
    if len(left_images) != len(right_images):
        raise ValueError("左右の画像枚数が一致しません")
    if len(left_images) == 0:
        raise ValueError("画像がありません")

    h, w = left_images[0].shape[:2]
    image_size = (w, h)
    square_m = square_size_mm / 1000.0

    # チェッカーボードの3Dオブジェクト点（Z=0平面、メートル）
    objp = np.zeros((pattern_size[0] * pattern_size[1], 3), np.float32)
    objp[:, :2] = np.mgrid[0 : pattern_size[0], 0 : pattern_size[1]].T.reshape(-1, 2)
    objp *= square_m

    obj_points: list[NDArray[np.float32]] = []
    img_points_l: list[NDArray[np.float32]] = []
    img_points_r: list[NDArray[np.float32]] = []

    for li, ri in zip(left_images, right_images):
        gl = li if li.ndim == 2 else cv2.cvtColor(li, cv2.COLOR_BGR2GRAY)
        gr = ri if ri.ndim == 2 else cv2.cvtColor(ri, cv2.COLOR_BGR2GRAY)
        cl = find_board_corners(gl, pattern_size)
        cr = find_board_corners(gr, pattern_size)
        if cl is None or cr is None:
            continue  # 両方で検出できたペアだけ採用
        obj_points.append(objp)
        img_points_l.append(cl)
        img_points_r.append(cr)

    if len(obj_points) < 3:
        raise ValueError(
            f"有効なステレオペアが不足しています（{len(obj_points)}組）。"
            "チェッカーボードが両カメラに同時に映るカットを増やしてください。"
        )

    return calibrate_from_points(obj_points, img_points_l, img_points_r, image_size)
