"""T-pose バインド骨格の構築検証。撮影姿勢に依らずバインドがT-poseになることを確認。"""

from __future__ import annotations

import numpy as np

from app.core.humanoid import HUMANOID_BONES, build_tpose_fbx_document
from app.core.synthetic import synthesize_pose_motion


def _bone(doc: dict, name: str) -> dict:
    return next(b for b in doc["bones"] if b["name"] == name)


def test_bind_pose_is_tpose_even_from_apose_capture() -> None:
    # synthesize_pose_motion は腕を下げたA-pose基準。これでもバインドはT-poseになるべき。
    motion = synthesize_pose_motion(num_frames=30, fps=30.0)
    doc = build_tpose_fbx_document(motion, fps=30.0)

    assert len(doc["bones"]) == len(HUMANOID_BONES) == 19
    names = {b["name"] for b in doc["bones"]}
    assert {"Hips", "LeftUpperArm", "RightUpperArm", "LeftFoot", "Head"} <= names

    hip_z = _bone(doc, "Hips")["rest_head"][2]

    # 腕は水平（rest_tail-rest_head が X 主体・Z ほぼ0）
    for arm in ("LeftUpperArm", "RightUpperArm", "LeftLowerArm"):
        b = _bone(doc, arm)
        dx = b["rest_tail"][0] - b["rest_head"][0]
        dz = b["rest_tail"][2] - b["rest_head"][2]
        assert abs(dx) > abs(dz) * 3, f"{arm} が水平でない"

    # 左右の手は反対側
    lh = _bone(doc, "LeftHand")["rest_head"][0]
    rh = _bone(doc, "RightHand")["rest_head"][0]
    assert lh * rh < 0, "左右の腕が同じ側にある"

    # 頭は腰より上、足は腰より下
    head_tail_z = _bone(doc, "Head")["rest_tail"][2]  # nose 位置
    assert head_tail_z > hip_z
    foot_z = _bone(doc, "LeftFoot")["rest_head"][2]  # ankle 位置
    assert foot_z < hip_z

    # 親参照が妥当（Hips はルート、他は既知ボーンを指す）
    roots = [b for b in doc["bones"] if b["parent"] is None]
    assert len(roots) == 1 and roots[0]["name"] == "Hips"
    for b in doc["bones"]:
        assert b["parent"] is None or b["parent"] in names

    # フレーム数・points 形状
    assert len(doc["frames"]) == 30
    assert len(doc["frames"][0]["points"]) == len(doc["joints"])


def test_legs_attach_to_hips() -> None:
    motion = synthesize_pose_motion(num_frames=10, fps=30.0)
    doc = build_tpose_fbx_document(motion, fps=30.0)
    assert _bone(doc, "LeftUpperLeg")["parent"] == "Hips"
    assert _bone(doc, "RightUpperLeg")["parent"] == "Hips"
