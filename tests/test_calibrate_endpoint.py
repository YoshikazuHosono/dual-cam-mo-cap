"""/calibrate/detect エンドポイントの検証（合成チェッカーボード画像で検出可否を確認）。

ブラウザが実際に送る経路（画像→multipart→findChessboardCorners）を画像レンダリングで再現する。
"""

from __future__ import annotations

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _checkerboard_png(inner_cols: int = 9, inner_rows: int = 6, sq: int = 40, margin: int = 60) -> bytes:
    """9x6内側コーナーのチェッカーボード画像(白縁付き)をPNGバイト列で返す。"""
    sx, sy = inner_cols + 1, inner_rows + 1
    w, h = sx * sq + 2 * margin, sy * sq + 2 * margin
    img = np.full((h, w), 255, np.uint8)
    for j in range(sy):
        for i in range(sx):
            if (i + j) % 2 == 0:
                y0, x0 = margin + j * sq, margin + i * sq
                img[y0 : y0 + sq, x0 : x0 + sq] = 0
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def test_calibrate_detect_finds_board() -> None:
    png = _checkerboard_png()
    r = client.post(
        "/calibrate/detect",
        files={
            "left": ("l.png", png, "image/png"),
            "right": ("r.png", png, "image/png"),
        },
        data={"pattern_cols": "9", "pattern_rows": "6"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["found_left"] is True
    assert body["found_right"] is True
    # 9x6 = 54 個の内側コーナーが返る
    assert len(body["corners_left"]) == 54


def test_calibrate_detect_reports_not_found_on_blank() -> None:
    blank = np.full((480, 640), 255, np.uint8)
    ok, buf = cv2.imencode(".png", blank)
    assert ok
    png = buf.tobytes()
    r = client.post(
        "/calibrate/detect",
        files={"left": ("l.png", png, "image/png"), "right": ("r.png", png, "image/png")},
        data={"pattern_cols": "9", "pattern_rows": "6"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found_left"] is False and body["found_right"] is False
