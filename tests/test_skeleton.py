"""スケルトン構築・FBX中間ドキュメントの検証。"""

from __future__ import annotations

import numpy as np

from app.core.skeleton import (
    ALL_JOINT_NAMES,
    BONES,
    build_fbx_document,
    camera_to_blender_world,
    synthesize_joints,
)
from app.core.synthetic import synthesize_pose_motion


def test_synthesize_joints_adds_five() -> None:
    motion = synthesize_pose_motion(num_frames=5, fps=30.0)  # (5,33,3)
    ext = synthesize_joints(motion)
    assert ext.shape == (5, 38, 3)
    # hips は左右股関節の中点
    hips = ext[:, 33]
    mid = (motion[:, 23] + motion[:, 24]) / 2.0
    assert np.allclose(hips, mid)


def test_camera_to_blender_is_z_up_and_upright() -> None:
    """カメラ座標(y下)→Blender(z上)変換で、頭が足より上(z大)に来る。"""
    motion = synthesize_pose_motion(num_frames=1, fps=30.0)
    ext = synthesize_joints(motion)
    world = camera_to_blender_world(ext)
    names = ALL_JOINT_NAMES
    head_z = world[0, names.index("head"), 2]
    foot_z = world[0, names.index("left_ankle"), 2]
    assert head_z > foot_z, "Blender世界で頭が足より上に来ていない"


def test_build_fbx_document_structure() -> None:
    motion = synthesize_pose_motion(num_frames=12, fps=30.0)
    doc = build_fbx_document(motion, fps=30.0, scale=1.0, up_axis="Y")
    assert doc["fps"] == 30.0
    assert doc["joints"] == ALL_JOINT_NAMES
    assert len(doc["frames"]) == 12
    # 各フレームの points は全関節分
    assert len(doc["frames"][0]["points"]) == len(ALL_JOINT_NAMES)
    # ボーンの head/tail/parent が既知の名前を指している
    joint_set = set(ALL_JOINT_NAMES)
    bone_names = {b["name"] for b in doc["bones"]}
    for b in doc["bones"]:
        assert b["head"] in joint_set
        assert b["tail"] in joint_set
        assert b["parent"] is None or b["parent"] in bone_names
    # ルートはちょうど1本
    roots = [b for b in doc["bones"] if b["parent"] is None]
    assert len(roots) == 1 and roots[0]["name"] == "hips"
    assert len(BONES) == len(doc["bones"])
