"""FastAPI エントリ・ルーティング。

エンドポイント:
  GET  /health        … 動作確認（Blender検出状況・キャリブ有無）
  POST /calibrate     … チェッカーボード画像ペアからステレオキャリブレーション
  POST /reconstruct   … 2視点ランドマーク列 → 3D関節列
  POST /export/fbx    … 3D関節列 → Blenderサブプロセスで FBX 生成しダウンロード
  GET  /api/dummy-request … 実機なしで試すための合成リクエスト

重要(ライセンス): このモジュールは `import bpy` をしない。FBX は app.blender 経由で
外部 Blender をサブプロセス実行する（GPL分離）。
"""

from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import blender, config
from .core import calibration as calib_mod
from .core import humanoid, skeleton, synthetic, triangulate
from .logging_setup import get_logger
from .models import (
    ExportFbxRequest,
    FrontendLog,
    HealthResponse,
    Point3DFrame,
    ReconstructRequest,
    ReconstructResponse,
)

__version__ = "0.1.0"

log = get_logger("api")
log_front = get_logger("frontend")

app = FastAPI(title="DualCam MoCap", version=__version__)

# セルフホスト(localhost)前提。dev時の vite(:5173) ↔ api(:8000) を通すため緩めに許可。
# 公開サーバーにはしない方針なので CORS は全許可で問題なし。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _get_calibration() -> tuple[calib_mod.StereoCalibration, bool]:
    """保存済みキャリブを読む。無ければ合成リグでフォールバック（土台を止めない）。

    Returns: (calibration, is_synthetic)
    """
    path = config.calibration_path()
    if path.exists():
        return calib_mod.StereoCalibration.load(path), False
    return calib_mod.make_synthetic_calibration(), True


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    path = config.calibration_path()
    has_calib = path.exists()
    rms: float | None = None
    if has_calib:
        try:
            rms = calib_mod.StereoCalibration.load(path).rms
        except (OSError, ValueError, KeyError):
            # 壊れた/古い形式のキャリブファイルでも /health は落とさない
            rms = None
    return HealthResponse(
        status="ok",
        blender_path=blender.find_blender(),
        has_calibration=has_calib,
        calibration_rms=rms,
        version=__version__,
    )


@app.post("/reconstruct", response_model=ReconstructResponse)
def reconstruct(req: ReconstructRequest) -> ReconstructResponse:
    if not req.left or not req.right:
        raise HTTPException(status_code=400, detail="left/right のフレームが空です")

    calib, is_synth = _get_calibration()
    log.info(
        "reconstruct: left=%d right=%d fps=%.1f calib=%s",
        len(req.left),
        len(req.right),
        req.fps,
        "synthetic(未キャリブ)" if is_synth else "saved",
    )
    left = [f.model_dump() for f in req.left]
    right = [f.model_dump() for f in req.right]

    pts = triangulate.reconstruct_sequence(
        left,
        right,
        calib.P1,
        calib.P2,
        calib.image_size,
        fps=req.fps or 30.0,
        smoothing_window=req.smoothing_window,
        visibility_threshold=req.visibility_threshold,
    )
    fps = req.fps or 30.0
    frames = [
        Point3DFrame(t=i / fps, points=pts[i].tolist()) for i in range(pts.shape[0])
    ]
    return ReconstructResponse(
        fps=fps, joints=skeleton.MEDIAPIPE_POSE_NAMES, frames=frames
    )


@app.post("/export/fbx")
def export_fbx(req: ExportFbxRequest) -> FileResponse:
    if not req.frames:
        raise HTTPException(status_code=400, detail="frames が空です")

    pts = np.array([f.points for f in req.frames], dtype=np.float64)  # (T, J, 3)
    if pts.ndim != 3 or pts.shape[1] < 33:
        raise HTTPException(
            status_code=400, detail=f"各フレームは33点必要です（受信: {pts.shape}）"
        )

    fps = req.options.fps or req.fps or 30.0
    # Unity Humanoid 向け: T-poseバインド＋FK回転で書き出す（標準リターゲット対応）
    doc = humanoid.build_tpose_fbx_document(
        pts[:, :33], fps, scale=req.options.scale, level_ground=req.options.level_ground
    )
    doc["up_axis"] = req.options.up_axis

    out_path = config.output_dir() / f"mocap_{uuid4().hex[:8]}.fbx"
    log.info(
        "export/fbx: frames=%d fps=%.1f scale=%s up=%s level=%s -> %s",
        pts.shape[0],
        fps,
        req.options.scale,
        req.options.up_axis,
        req.options.level_ground,
        out_path.name,
    )
    try:
        blender.run_build_fbx(doc, out_path)
    except FileNotFoundError as exc:
        # Blender 未検出は利用者の環境問題なので 503 で明示
        log.error("export/fbx: Blender 未検出 - %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        # Blender 実行失敗。stderr/stdout を含む詳細をサーバーログに残す
        log.exception("export/fbx: Blender 実行に失敗")
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    log.info("export/fbx: 成功 %s (%d bytes)", out_path.name, out_path.stat().st_size)
    return FileResponse(
        out_path, media_type="application/octet-stream", filename="dualcam_mocap.fbx"
    )


# VRM は glTF(glb) なので Blender 標準 glTF インポータで読める。拡張子→インポータ種別の対応。
_MODEL_KIND = {"glb": "gltf", "gltf": "gltf", "vrm": "gltf", "fbx": "fbx"}
# Blender の glTF インポータは拡張子で形式を判定するので、VRM は .glb として渡す。
_TEMP_EXT = {"glb": ".glb", "gltf": ".gltf", "vrm": ".glb", "fbx": ".fbx"}


@app.post("/export/retarget_fbx")
async def export_retarget_fbx(
    model: UploadFile = File(...),
    payload: str = Form(...),
) -> FileResponse:
    """撮影モーションを利用者のモデルに焼き込んだキャラ入りFBXを生成する（Stage 2）。

    multipart/form-data:
      - model: 利用者の3Dモデル(.glb/.gltf/.vrm/.fbx)。
      - payload: JSON {fps, frames:[{t,points}], options:{scale,up_axis,fps,level_ground},
                       bone_map:{人体骨名: モデル骨名|null}}

    動きの数理は /export/fbx と同じ build_tpose_fbx_document を再利用し（前傾レベリング・
    床接地・One Euro 平滑を共通化）、Blender 側でモデル骨へ焼き込む。`import bpy` はしない。
    """
    try:
        data = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"payload が不正なJSONです: {exc}") from exc

    frames = data.get("frames") or []
    bone_map = data.get("bone_map") or {}
    if not frames:
        raise HTTPException(status_code=400, detail="frames が空です")
    if not any(bone_map.values()):
        raise HTTPException(status_code=400, detail="bone_map が空です（モデルの骨対応がありません）")

    pts = np.array([f["points"] for f in frames], dtype=np.float64)  # (T, J, 3)
    if pts.ndim != 3 or pts.shape[1] < 33:
        raise HTTPException(
            status_code=400, detail=f"各フレームは33点必要です（受信: {pts.shape}）"
        )

    opts = data.get("options") or {}
    fps = float(opts.get("fps") or data.get("fps") or 30.0)
    scale = float(opts.get("scale", 1.0))
    up_axis = str(opts.get("up_axis", "Y"))
    level_ground = bool(opts.get("level_ground", True))

    ext = (model.filename or "").rsplit(".", 1)[-1].lower()
    kind = _MODEL_KIND.get(ext)
    if kind is None:
        raise HTTPException(
            status_code=400,
            detail=f"未対応のモデル形式です(.{ext})。.glb / .gltf / .vrm / .fbx に対応しています。",
        )

    doc = humanoid.build_tpose_fbx_document(
        pts[:, :33], fps, scale=scale, level_ground=level_ground
    )
    doc["up_axis"] = up_axis
    doc["bone_map"] = bone_map

    # アップロードされたモデルを一時ファイルへ（VRM は .glb として保存し標準glTFで読ませる）。
    with tempfile.TemporaryDirectory(prefix="dualcam_model_") as tmpdir:
        model_path = Path(tmpdir) / f"model{_TEMP_EXT[ext]}"
        model_path.write_bytes(await model.read())

        out_path = config.output_dir() / f"mocap_char_{uuid4().hex[:8]}.fbx"
        mapped = sum(1 for v in bone_map.values() if v)
        log.info(
            "export/retarget_fbx: frames=%d fps=%.1f model=%s(%s) mapped=%d -> %s",
            pts.shape[0],
            fps,
            model.filename,
            kind,
            mapped,
            out_path.name,
        )
        try:
            blender.run_build_retarget_fbx(doc, model_path, kind, out_path)
        except FileNotFoundError as exc:
            log.error("export/retarget_fbx: Blender 未検出 - %s", exc)
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except RuntimeError as exc:
            log.exception("export/retarget_fbx: Blender 実行に失敗")
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    log.info(
        "export/retarget_fbx: 成功 %s (%d bytes)", out_path.name, out_path.stat().st_size
    )
    return FileResponse(
        out_path, media_type="application/octet-stream", filename="dualcam_character.fbx"
    )


@app.post("/calibrate")
async def calibrate(
    left: list[UploadFile] = File(...),
    right: list[UploadFile] = File(...),
    pattern_cols: int = Form(9),
    pattern_rows: int = Form(6),
    square_mm: float = Form(25.0),
) -> dict:
    """チェッカーボード画像ペア群からステレオキャリブレーションを行い保存する。

    左右は同じ枚数・同じ撮影タイミングのペアで送ること（詳細は docs/CALIBRATION.md）。
    """
    if len(left) != len(right):
        raise HTTPException(status_code=400, detail="left/right の画像枚数が一致しません")

    async def _decode(files: list[UploadFile]) -> list[np.ndarray]:
        imgs: list[np.ndarray] = []
        for f in files:
            buf = np.frombuffer(await f.read(), dtype=np.uint8)
            img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if img is None:
                raise HTTPException(status_code=400, detail=f"画像をデコードできません: {f.filename}")
            imgs.append(img)
        return imgs

    left_imgs = await _decode(left)
    right_imgs = await _decode(right)

    try:
        calib = calib_mod.stereo_calibrate(
            left_imgs, right_imgs, (pattern_cols, pattern_rows), square_mm
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    calib.save(config.calibration_path())
    log.info("calibrate: 保存 rms=%.3fpx size=%s pairs=%d", calib.rms, calib.image_size, len(left))
    return {
        "status": "ok",
        "rms_px": calib.rms,
        "image_size": list(calib.image_size),
        "saved_to": str(config.calibration_path()),
    }


@app.post("/calibrate/detect")
async def calibrate_detect(
    left: UploadFile = File(...),
    right: UploadFile = File(...),
    pattern_cols: int = Form(9),
    pattern_rows: int = Form(6),
) -> dict:
    """1ペアの画像でチェッカーボード検出可否＋コーナー(正規化座標)を返す。撮影中の即フィードバック用。"""
    pattern = (pattern_cols, pattern_rows)

    async def _detect(upload: UploadFile) -> tuple[bool, list[list[float]]]:
        buf = np.frombuffer(await upload.read(), dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise HTTPException(status_code=400, detail=f"画像をデコードできません: {upload.filename}")
        h, w = img.shape[:2]
        # 大きすぎる時だけ控えめに縮小（検出精度を保つため最小限に）
        scale = 1280.0 / w if w > 1280 else 1.0
        small = cv2.resize(img, (int(w * scale), int(h * scale))) if scale < 1.0 else img
        sh, sw = small.shape[:2]
        corners = calib_mod.find_board_corners(small, pattern)
        pts = (
            [[float(c[0][0] / sw), float(c[0][1] / sh)] for c in corners]
            if corners is not None
            else []
        )
        return corners is not None, pts

    fl, cl = await _detect(left)
    fr, cr = await _detect(right)
    return {"found_left": fl, "found_right": fr, "corners_left": cl, "corners_right": cr}


@app.post("/log")
def client_log(entry: FrontendLog) -> dict:
    """フロントからのログを受けてサーバーのログファイルに集約する（[frontend] として記録）。"""
    level = getattr(logging, entry.level.upper(), logging.INFO)
    log_front.log(level, "%s | %s", entry.message, entry.context or {})
    return {"ok": True}


@app.get("/api/dummy-request", response_model=ReconstructRequest)
def dummy_request(num_frames: int = 90, fps: float = 30.0) -> ReconstructRequest:
    """実機カメラ無しでパイプラインを試すための合成 /reconstruct リクエストを返す。"""
    return ReconstructRequest(**synthetic.make_dummy_reconstruct_request(num_frames, fps))


# ---- 静的フロントエンド配信（ビルド済みがあれば）。API ルートの後にマウントすること ----
_dist = config.frontend_dist()
if _dist.exists():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="frontend")
