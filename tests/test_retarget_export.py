"""キャラ焼き込みFBX出力（Stage2）の検証。

純粋関数（骨名の正規化・対応解決）は常時テストし、Blender を要する焼き込み本体は
Blender がある時だけ E2E で検証する。E2E は外部モデルに依存しないよう、本プロジェクト自身の
/export/fbx が吐く Humanoid 骨入りFBXを「モデル」として食わせ、identity な BoneMap で焼く。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import blender
from app.core.humanoid import HUMANOID_BONES
from app.main import app

client = TestClient(app)

# scripts/build_retarget_fbx.py を bpy 無しで読み込み、純粋関数だけテストする。
_SCRIPT = Path(__file__).resolve().parent.parent / "server" / "scripts" / "build_retarget_fbx.py"
_spec = importlib.util.spec_from_file_location("build_retarget_fbx", _SCRIPT)
brf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(brf)


# ---- 純粋関数 -------------------------------------------------------------------

def test_normalize_bone_name_strips_mixamo_and_punctuation() -> None:
    assert brf.normalize_bone_name("mixamorig:LeftArm") == "leftarm"
    assert brf.normalize_bone_name("mixamorig_LeftArm") == "leftarm"
    assert brf.normalize_bone_name("Left_Arm") == "leftarm"
    assert brf.normalize_bone_name("upper_arm.L") == "upperarml"


def test_resolve_bone_bindings_exact_and_normalized() -> None:
    # 完全一致を最優先しつつ、無いものは正規化名でフォールバックする。
    available = ["mixamorig:Hips", "Spine", "neck"]
    # Neck は要求 "mixamorig:Neck" が完全一致しないが、正規化("neck")で "neck" に当たる。
    bone_map = {"Hips": "mixamorig:Hips", "Spine": "Spine", "Neck": "mixamorig:Neck", "Head": "Skull"}
    resolved = brf.resolve_bone_bindings(bone_map, available)
    assert resolved["Hips"] == "mixamorig:Hips"  # 完全一致
    assert resolved["Spine"] == "Spine"  # 完全一致
    assert resolved["Neck"] == "neck"  # 正規化一致（"neck"）
    assert resolved["Head"] is None  # 当たらない（"skull" は無い）


def test_child_bone_of_endpoints_have_no_child() -> None:
    bones = [
        {"name": b[0], "parent": b[3], "head_joint": b[1], "tail_joint": b[2]}
        for b in HUMANOID_BONES
    ]
    children = brf.child_bone_of(bones)
    # 末端骨は子なし（＝駆動しない・親追従）。
    for end in ("Head", "LeftHand", "RightHand", "LeftFoot", "RightFoot"):
        assert children[end] is None, f"{end} に子があってはいけない"
    # 連結している骨は正しい子を指す。
    assert children["LeftUpperArm"] == "LeftLowerArm"
    assert children["Hips"] == "Spine"
    assert children["LeftShoulder"] == "LeftUpperArm"


# ---- 入力バリデーション（Blender 不要） -----------------------------------------

def _dummy_recon() -> dict:
    req = client.get("/api/dummy-request", params={"num_frames": 16}).json()
    return client.post("/reconstruct", json=req).json()


def test_retarget_rejects_empty_bone_map() -> None:
    rec = _dummy_recon()
    payload = {
        "fps": rec["fps"],
        "frames": rec["frames"],
        "options": {"scale": 1.0, "up_axis": "Y"},
        "bone_map": {b[0]: None for b in HUMANOID_BONES},
    }
    r = client.post(
        "/export/retarget_fbx",
        data={"payload": json.dumps(payload)},
        files={"model": ("m.fbx", b"dummy", "application/octet-stream")},
    )
    assert r.status_code == 400, r.text


def test_retarget_rejects_unknown_model_format() -> None:
    rec = _dummy_recon()
    payload = {
        "fps": rec["fps"],
        "frames": rec["frames"],
        "bone_map": {"Hips": "Hips"},
    }
    r = client.post(
        "/export/retarget_fbx",
        data={"payload": json.dumps(payload)},
        files={"model": ("m.obj", b"dummy", "application/octet-stream")},
    )
    assert r.status_code == 400, r.text


# ---- E2E（Blender 必須） --------------------------------------------------------

@pytest.mark.skipif(blender.find_blender() is None, reason="Blender 未インストール")
def test_retarget_bakes_onto_self_exported_fbx(tmp_path) -> None:
    """自前の /export/fbx 出力（Humanoid骨入りFBX）をモデルにして identity マップで焼く。"""
    rec = _dummy_recon()

    # 1) まず通常の Humanoid FBX を作り、それを「利用者のモデル」として使う。
    base = client.post(
        "/export/fbx",
        json={"fps": rec["fps"], "frames": rec["frames"], "options": {"scale": 1.0, "up_axis": "Y"}},
    )
    assert base.status_code == 200, base.text
    model_path = tmp_path / "model.fbx"
    model_path.write_bytes(base.content)

    # 2) identity な BoneMap（骨名が完全一致するので素直に焼ける）。
    bone_map = {b[0]: b[0] for b in HUMANOID_BONES}
    payload = {
        "fps": rec["fps"],
        "frames": rec["frames"],
        "options": {"scale": 1.0, "up_axis": "Y", "level_ground": True},
        "bone_map": bone_map,
    }
    with model_path.open("rb") as fh:
        r = client.post(
            "/export/retarget_fbx",
            data={"payload": json.dumps(payload)},
            files={"model": ("model.fbx", fh, "application/octet-stream")},
        )
    assert r.status_code == 200, r.text
    out = tmp_path / "char.fbx"
    out.write_bytes(r.content)
    assert out.stat().st_size > 1000  # それなりのサイズの焼き込みFBXが返る
