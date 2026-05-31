"""API の Pydantic スキーマ。CLAUDE.md の「データ形式（モジュール間の契約）」に一致させる。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Landmark(BaseModel):
    """1視点・1点の2Dランドマーク（MediaPipe Pose）。x,y は 0..1 正規化座標。"""

    x: float
    y: float
    z: float = 0.0
    visibility: float = 1.0


class Frame(BaseModel):
    """1視点・1フレームのランドマーク集合。"""

    t: float = 0.0
    landmarks: list[Landmark] = Field(default_factory=list)


class ReconstructRequest(BaseModel):
    """2視点のランドマーク列。/reconstruct の入力。"""

    fps: float = 30.0
    left: list[Frame]
    right: list[Frame]
    smoothing_window: int = 5
    visibility_threshold: float = 0.3


class Point3DFrame(BaseModel):
    """1フレームの3D関節列。points[i] は joints[i] に対応する [x,y,z]（メートル）。"""

    t: float = 0.0
    points: list[list[float]]


class ReconstructResponse(BaseModel):
    """/reconstruct の出力 / FBX入力。座標はカメラ1基準・メートル。"""

    fps: float
    joints: list[str]
    frames: list[Point3DFrame]


class ExportOptions(BaseModel):
    """FBX 出力オプション（編集画面で選択）。"""

    scale: float = 1.0
    up_axis: Literal["Y", "Z"] = "Y"
    fps: float | None = None  # 未指定なら入力の fps を使う
    # 床の傾き（カメラ俯角/ロール由来の前傾・斜め）を自動補正する。意図的に傾く演技では切る。
    level_ground: bool = True


class ExportFbxRequest(BaseModel):
    """/export/fbx の入力。reconstruct 結果（3D点列）＋出力オプション。"""

    fps: float = 30.0
    frames: list[Point3DFrame]
    options: ExportOptions = Field(default_factory=ExportOptions)


class HealthResponse(BaseModel):
    status: str
    blender_path: str | None
    has_calibration: bool
    calibration_rms: float | None = None  # キャリブ済みなら再投影誤差(px)。UIで「キャリブ済み」表示に使う
    version: str


class FrontendLog(BaseModel):
    """フロントエンドから送られるログ1件（/log）。サーバーのログファイルに集約する。"""

    level: str = "info"  # info / warn / error
    message: str
    context: dict | None = None
