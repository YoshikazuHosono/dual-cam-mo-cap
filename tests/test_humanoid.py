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


def _camera_upright_pose(num_frames: int = 20) -> np.ndarray:
    """カメラ座標(y下,z前)で直立した (T,33,3)。前傾レベリング検証の素材。"""
    cam = np.zeros((num_frames, 33, 3))
    cam[:] = np.array([0.0, 0.0, 2.5])  # 既定はおおよそ体の中心
    joints = {
        0: [0.0, -0.78, 2.5],  # nose
        7: [-0.07, -0.72, 2.5],  # left_ear
        8: [0.07, -0.72, 2.5],  # right_ear
        11: [-0.18, -0.5, 2.5],  # left_shoulder
        12: [0.18, -0.5, 2.5],  # right_shoulder
        23: [-0.12, 0.0, 2.5],  # left_hip
        24: [0.12, 0.0, 2.5],  # right_hip
        25: [-0.11, 0.42, 2.5],  # left_knee
        26: [0.11, 0.42, 2.5],  # right_knee
        27: [-0.1, 0.85, 2.5],  # left_ankle
        28: [0.1, 0.85, 2.5],  # right_ankle
    }
    for i, p in joints.items():
        cam[:, i] = p
    return cam


def _pitch_x(pts: np.ndarray, deg: float) -> np.ndarray:
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    rot = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])
    return pts @ rot.T


def _body_axis_z_and_y(doc: dict) -> tuple[float, float]:
    """doc フレームの体軸(neck→ankle中点)の中央値方向の z, y 成分を返す。"""
    arr = np.array([f["points"] for f in doc["frames"]])  # (T,38,3)
    idx = {n: i for i, n in enumerate(doc["joints"])}
    ankle_mid = (arr[:, idx["left_ankle"]] + arr[:, idx["right_ankle"]]) / 2.0
    axis = arr[:, idx["neck"]] - ankle_mid
    axis = axis / np.linalg.norm(axis, axis=1)[:, None]
    med = np.median(axis, axis=0)
    return float(med[2]), float(med[1])


def test_level_ground_corrects_forward_tilt() -> None:
    """カメラを前傾(俯角)させた撮影でも level_ground=True なら体軸が鉛直へ戻る。"""
    cam = _pitch_x(_camera_upright_pose(), 18.0)  # 18°のカメラ前傾を模擬

    on_z, _ = _body_axis_z_and_y(build_tpose_fbx_document(cam, fps=30.0, level_ground=True))
    off_z, off_y = _body_axis_z_and_y(
        build_tpose_fbx_document(cam, fps=30.0, level_ground=False)
    )

    assert on_z > 0.99, f"補正ONで体軸が鉛直に戻っていない (z={on_z})"
    assert off_z < 0.99, f"補正OFFなのに傾きが消えている (z={off_z})"
    assert abs(off_y) > 0.1, f"補正OFFで前傾(Y成分)が出ていない (y={off_y})"


def _camera_standing_with_feet(num_frames: int = 8) -> np.ndarray:
    """足先・かかとまで埋めた直立ポーズ (T,33,3)。カメラ座標(y下)。接地検証用。"""
    cam = np.zeros((num_frames, 33, 3))
    cam[:] = np.array([0.0, 0.0, 2.5])
    pose = {
        0: [0.0, -0.78, 2.5],  # nose
        7: [-0.07, -0.72, 2.5],  # left_ear
        8: [0.07, -0.72, 2.5],  # right_ear
        11: [-0.18, -0.5, 2.5],  # left_shoulder
        12: [0.18, -0.5, 2.5],  # right_shoulder
        23: [-0.12, 0.0, 2.5],  # left_hip
        24: [0.12, 0.0, 2.5],  # right_hip
        25: [-0.11, 0.42, 2.5],  # left_knee
        26: [0.11, 0.42, 2.5],  # right_knee
        27: [-0.1, 0.85, 2.5],  # left_ankle
        28: [0.1, 0.85, 2.5],  # right_ankle
        29: [-0.1, 0.88, 2.45],  # left_heel（y最大＝最も低い＝接地点）
        30: [0.1, 0.88, 2.45],  # right_heel
        31: [-0.1, 0.85, 2.62],  # left_foot_index
        32: [0.1, 0.85, 2.62],  # right_foot_index
    }
    for i, p in pose.items():
        cam[:, i] = p
    return cam


def test_feet_grounded_to_floor() -> None:
    """level_ground=True のとき、出力フレームで最も低い足が床(z≈0)に接地する。"""
    doc = build_tpose_fbx_document(_camera_standing_with_feet(), fps=30.0, level_ground=True)

    names = doc["joints"]
    cols = [names.index(j) for j in ("left_heel", "right_heel", "left_foot_index", "right_foot_index")]
    mid = np.array(doc["frames"][len(doc["frames"]) // 2]["points"])
    lowest_foot_z = float(mid[cols, 2].min())
    # 直立なので接地点はほぼ床。数cm以内に収まっていること。
    assert abs(lowest_foot_z) < 0.02, f"足が床に接地していない (z={lowest_foot_z})"
    # 体は床より上（hips が正の高さ）。
    assert mid[names.index("hips")][2] > 0.3
