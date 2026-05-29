"""HTTP経由のE2E。/reconstruct は常時、/export/fbx は Blender がある時だけ検証する。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import blender
from app.main import app

client = TestClient(app)


def test_health() -> None:
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "blender_path" in body


def test_reconstruct_dummy_via_http() -> None:
    req = client.get("/api/dummy-request", params={"num_frames": 20, "fps": 30.0}).json()
    r = client.post("/reconstruct", json=req)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["fps"] == 30.0
    assert len(data["joints"]) == 33
    assert len(data["frames"]) == 20
    assert len(data["frames"][0]["points"]) == 33


def test_reconstruct_rejects_empty() -> None:
    r = client.post("/reconstruct", json={"fps": 30.0, "left": [], "right": []})
    assert r.status_code == 400


@pytest.mark.skipif(blender.find_blender() is None, reason="Blender 未インストール")
def test_export_fbx_dummy_via_http(tmp_path) -> None:
    req = client.get("/api/dummy-request", params={"num_frames": 30}).json()
    rec = client.post("/reconstruct", json=req).json()
    payload = {
        "fps": rec["fps"],
        "frames": rec["frames"],
        "options": {"scale": 1.0, "up_axis": "Y"},
    }
    r = client.post("/export/fbx", json=payload)
    assert r.status_code == 200, r.text
    out = tmp_path / "o.fbx"
    out.write_bytes(r.content)
    assert out.stat().st_size > 1000  # それなりのサイズのFBXが返る
