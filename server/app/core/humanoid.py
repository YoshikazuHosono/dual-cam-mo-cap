"""Unity Humanoid 向け T-pose バインド FBX ドキュメント生成。

標準リターゲット（Unity Humanoid 等）は「バインド姿勢＝T-pose」「アニメ＝そこからのFK回転」を前提にする。
旧 build_fbx_document はバインドを撮影1フレーム目にしていたため標準リターゲットがズレた。
ここでは:
- 撮影の比率（ボーン長の中央値）で組んだ**正準T-pose**をバインド姿勢にする。
- ボーン名を Unity Humanoid が自動マップしやすい名前にする。
- 各フレームの関節ワールド座標（Blender Z-up, 平滑化済み）を同梱し、build_fbx 側で
  「各ボーンを撮影方向へ向ける」FK回転に変換してキーフレーム化する。
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from .skeleton import (
    ALL_JOINT_NAMES,
    camera_to_blender_world,
    estimate_up_vector,
    ground_to_floor,
    level_to_upright,
    synthesize_joints,
)
from .triangulate import one_euro_filter

# (ボーン名, head関節, tail関節, 親ボーン名, グループ)
# グループで T-pose の正準方向を決める: up=上, arm=水平, leg=下, foot=前
HUMANOID_BONES: list[tuple[str, str, str, str | None, str]] = [
    ("Hips", "hips", "spine", None, "up"),
    ("Spine", "spine", "chest", "Hips", "up"),
    ("Chest", "chest", "neck", "Spine", "up"),
    ("Neck", "neck", "head", "Chest", "up"),
    ("Head", "head", "nose", "Neck", "up"),
    ("LeftShoulder", "chest", "left_shoulder", "Chest", "arm"),
    ("LeftUpperArm", "left_shoulder", "left_elbow", "LeftShoulder", "arm"),
    ("LeftLowerArm", "left_elbow", "left_wrist", "LeftUpperArm", "arm"),
    ("LeftHand", "left_wrist", "left_index", "LeftLowerArm", "arm"),
    ("RightShoulder", "chest", "right_shoulder", "Chest", "arm"),
    ("RightUpperArm", "right_shoulder", "right_elbow", "RightShoulder", "arm"),
    ("RightLowerArm", "right_elbow", "right_wrist", "RightUpperArm", "arm"),
    ("RightHand", "right_wrist", "right_index", "RightLowerArm", "arm"),
    ("LeftUpperLeg", "left_hip", "left_knee", "Hips", "leg"),
    ("LeftLowerLeg", "left_knee", "left_ankle", "LeftUpperLeg", "leg"),
    ("LeftFoot", "left_ankle", "left_foot_index", "LeftLowerLeg", "foot"),
    ("RightUpperLeg", "right_hip", "right_knee", "Hips", "leg"),
    ("RightLowerLeg", "right_knee", "right_ankle", "RightUpperLeg", "leg"),
    ("RightFoot", "right_ankle", "right_foot_index", "RightLowerLeg", "foot"),
]

# 撮影方向からの向き合わせを行わず rest のままにするボーン（鼻方向だとお辞儀するため）
HEAD_BONE = "Head"


def _smooth_positions(arr: NDArray[np.float64], window: int, fps: float) -> NDArray[np.float64]:
    """(T,J,3) を One Euro Filter で平滑。window<=1 で無効。

    reconstruct 経路で既に One Euro 済みの入力にも乗るので、二重平滑でラグが増えないよう
    min_cutoff を高めにして軽くかける（直接 humanoid を叩くダミー経路ではこれが唯一の平滑）。
    """
    if window <= 1 or arr.shape[0] <= 2:
        return arr
    return one_euro_filter(arr, fps, min_cutoff=2.0, beta=0.7)


def build_tpose_fbx_document(
    points_3d: NDArray[np.float64],
    fps: float,
    *,
    scale: float = 1.0,
    smoothing_window: int = 7,
    level_ground: bool = True,
) -> dict:
    """(T,33,3) カメラ座標の3D点列 → T-pose バインドの FBX 中間ドキュメント。

    Returns:
        {
          fps, up_axis, scale, joints,
          bones: [{name, parent, head_joint, tail_joint, rest_head[xyz], rest_tail[xyz], group}],
          frames: [{points: [[x,y,z] ... joints順]}],   # Blender世界(Z-up), 平滑化, hips始点をrestに移動済み
          head_bone
        }
    """
    pts = synthesize_joints(np.asarray(points_3d, dtype=np.float64))  # (T,38,3) カメラ系
    world = camera_to_blender_world(pts, scale=scale)  # (T,38,3) Blender Z-up
    # カメラの俯角/ロール由来の前傾・斜めを補正（被写体の上方向を鉛直へ立て直す）。
    if level_ground:
        world = level_to_upright(world, estimate_up_vector(world, ALL_JOINT_NAMES))
    world = _smooth_positions(world, smoothing_window, fps)
    # 足を床(z=0)へ接地させる。leveling で +Z が鉛直になった後に行う必要があるので
    # level_ground と連動させる（向きを直さないまま床合わせしても無意味なため）。
    if level_ground:
        world = ground_to_floor(world, ALL_JOINT_NAMES)
    t_len = world.shape[0]
    jidx = {n: i for i, n in enumerate(ALL_JOINT_NAMES)}

    def jp(name: str) -> NDArray[np.float64]:
        return world[:, jidx[name]]  # (T,3)

    # ボーン長(中央値)と代表方向
    blen: dict[str, float] = {}
    medd: dict[str, NDArray[np.float64]] = {}
    for bn, h, t, _par, _grp in HUMANOID_BONES:
        v = jp(t) - jp(h)
        ln = np.linalg.norm(v, axis=1)
        blen[bn] = float(np.median(ln)) or 0.1
        valid = ln > 1e-9
        dirs = v[valid] / ln[valid][:, None]
        medd[bn] = np.median(dirs, axis=0) if len(dirs) else np.array([0.0, 0.0, 1.0])

    # 正準T-pose方向（左右の符号は撮影から取って鏡像化を防ぐ）
    cdir: dict[str, NDArray[np.float64]] = {}
    for bn, _h, _t, _par, grp in HUMANOID_BONES:
        if grp == "up":
            cdir[bn] = np.array([0.0, 0.0, 1.0])
        elif grp == "arm":
            sx = 1.0 if medd[bn][0] >= 0 else -1.0
            cdir[bn] = np.array([sx, 0.0, 0.0])
        elif grp == "leg":
            cdir[bn] = np.array([0.0, 0.0, -1.0])
        else:  # foot
            sy = 1.0 if medd[bn][1] >= 0 else -1.0
            cdir[bn] = np.array([0.0, sy, 0.0])

    # rest(T-pose)関節位置を構築
    hip_h = float(np.median(jp("hips")[:, 2]))
    rest: dict[str, NDArray[np.float64]] = {"hips": np.array([0.0, 0.0, hip_h])}
    for hipname in ("left_hip", "right_hip"):
        mx = float(np.median(jp(hipname)[:, 0] - jp("hips")[:, 0]))
        drop = float(np.median(jp("hips")[:, 2] - jp(hipname)[:, 2]))
        rest[hipname] = np.array([mx, 0.0, hip_h - drop])
    for bn, h, t, _par, _grp in HUMANOID_BONES:
        if h not in rest:
            rest[h] = rest["hips"]
        rest[t] = rest[h] + cdir[bn] * blen[bn]

    # 水平(x,y)は hips始点を原点へ寄せる（相対ルートモーション・その場始点）。
    # 鉛直(z)は ground_to_floor で合わせた接地基準を壊さないよう触らない。
    offset = rest["hips"] - jp("hips")[0]
    offset[2] = 0.0
    world_off = world + offset

    bones = [
        {
            "name": bn,
            "parent": par,
            "head_joint": h,
            "tail_joint": t,
            "rest_head": rest[h].tolist(),
            "rest_tail": rest[t].tolist(),
            "group": grp,
        }
        for bn, h, t, par, grp in HUMANOID_BONES
    ]
    frames = [{"points": world_off[f].tolist()} for f in range(t_len)]
    return {
        "fps": float(fps),
        "up_axis": "Y",
        "scale": float(scale),
        "joints": ALL_JOINT_NAMES,
        "bones": bones,
        "frames": frames,
        "head_bone": HEAD_BONE,
    }
