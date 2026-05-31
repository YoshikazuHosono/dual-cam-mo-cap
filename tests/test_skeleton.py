"""スケルトン構築・FBX中間ドキュメントの検証。"""

from __future__ import annotations

import numpy as np

from app.core.skeleton import (
    ALL_JOINT_NAMES,
    BONES,
    build_fbx_document,
    camera_to_blender_world,
    estimate_up_vector,
    ground_to_floor,
    level_to_upright,
    synthesize_joints,
)
from app.core.synthetic import synthesize_pose_motion


def _rot_x(deg: float) -> np.ndarray:
    """X軸まわりの回転行列（前傾を模擬するため）。"""
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]])


def _upright_world(num_frames: int = 12) -> np.ndarray:
    """ワールド(Z-up)で直立した骨格の (T,38,3)。leveling 検証用に体軸を +Z に立てる。"""
    pts = np.zeros((num_frames, len(ALL_JOINT_NAMES), 3))
    idx = {n: i for i, n in enumerate(ALL_JOINT_NAMES)}
    # 体軸が +Z（hips→neck 上向き, ankle は下）
    pts[:, idx["hips"]] = [0.0, 0.0, 1.0]
    pts[:, idx["neck"]] = [0.0, 0.0, 1.5]
    pts[:, idx["left_ankle"]] = [-0.1, 0.0, 0.05]
    pts[:, idx["right_ankle"]] = [0.1, 0.0, 0.05]
    return pts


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


def test_estimate_up_vector_recovers_tilt() -> None:
    """直立骨格を既知角だけ傾けると、推定 up ベクトルが同じ傾きを復元する。"""
    base = _upright_world()
    rot = _rot_x(15.0)
    tilted = base @ rot.T  # 全点を15°前傾
    up = estimate_up_vector(tilted, ALL_JOINT_NAMES)
    expected = rot @ np.array([0.0, 0.0, 1.0])
    assert np.allclose(up, expected, atol=1e-6), f"up={up} expected={expected}"


def test_estimate_up_vector_defaults_when_missing() -> None:
    """必要関節が無い形状では既定の +Z を返す（落ちない）。"""
    up = estimate_up_vector(np.zeros((3, 33, 3)), ALL_JOINT_NAMES[:33])
    assert np.allclose(up, [0.0, 0.0, 1.0])


def test_level_to_upright_restores_vertical_and_is_rigid() -> None:
    """傾けた骨格を leveling すると体軸が +Z に戻り、関節間距離が保存される。"""
    base = _upright_world()
    rot = _rot_x(20.0)
    tilted = base @ rot.T
    up = estimate_up_vector(tilted, ALL_JOINT_NAMES)
    leveled = level_to_upright(tilted, up)

    idx = {n: i for i, n in enumerate(ALL_JOINT_NAMES)}
    axis = leveled[:, idx["neck"]] - (
        leveled[:, idx["left_ankle"]] + leveled[:, idx["right_ankle"]]
    ) / 2.0
    axis = axis / np.linalg.norm(axis, axis=1)[:, None]
    assert axis[:, 2].min() > 0.999, "leveling 後に体軸が鉛直へ戻っていない"

    # 剛体回転なので関節間距離は不変
    d_before = np.linalg.norm(tilted[:, idx["neck"]] - tilted[:, idx["hips"]], axis=1)
    d_after = np.linalg.norm(leveled[:, idx["neck"]] - leveled[:, idx["hips"]], axis=1)
    assert np.allclose(d_before, d_after, atol=1e-9)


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


def test_ground_to_floor_puts_feet_at_zero() -> None:
    """足が床より上に浮いた点群を接地させると、最も低い足が z≈0 に来る。"""
    names = ALL_JOINT_NAMES
    idx = {n: i for i, n in enumerate(names)}
    pts = np.zeros((8, len(names), 3))
    # 足の点（くるぶし・かかと・つま先）を一律 0.5 に置く＝床が 0.5 にある状態
    foot = ("left_ankle", "right_ankle", "left_heel", "right_heel", "left_foot_index", "right_foot_index")
    for t in range(8):
        pts[t, idx["hips"]] = [0, 0, 1.5]  # 全体が床(0.5)より上に浮いている
        for f in foot:
            pts[t, idx[f]] = [0.1, 0, 0.5]
    grounded = ground_to_floor(pts, names)
    # 接地後、足は z≈0、hips は 0.5 ぶん下がって 1.0（水平移動なし）
    np.testing.assert_allclose(grounded[3, idx["left_foot_index"]][2], 0.0, atol=1e-9)
    np.testing.assert_allclose(grounded[3, idx["hips"]][2], 1.0, atol=1e-9)
    np.testing.assert_allclose(grounded[..., :2], pts[..., :2])  # x,y は不変


def test_ground_to_floor_ignores_lifted_foot() -> None:
    """片足を上げているフレームがあっても、接地足を基準に床を取る（浮かせない）。"""
    names = ALL_JOINT_NAMES
    idx = {n: i for i, n in enumerate(names)}
    pts = np.zeros((10, len(names), 3))
    for t in range(10):
        pts[t, idx["left_foot_index"]] = [0.1, 0, 0.0]  # 左は常に接地
        # 右足は歩行で上下（0.0〜0.3）。接地基準は左の 0.0 であるべき
        pts[t, idx["right_foot_index"]] = [-0.1, 0, 0.3 * (t % 2)]
    grounded = ground_to_floor(pts, names)
    # 接地している左足が床(0)に保たれ、持ち上げた瞬間も床へ落とし込まれない
    assert grounded[:, idx["left_foot_index"], 2].max() < 1e-6
    assert grounded[:, idx["right_foot_index"], 2].max() > 0.2
