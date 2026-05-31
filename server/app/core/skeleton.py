"""MediaPipe Pose 33点 → ボーン階層・FBX中間ドキュメント生成。

役割:
- MediaPipe の33ランドマークには腰(hips)・背骨(spine)・首(neck)の明示点が無いので、
  肩・腰の中点などから合成関節を作る。
- 親子関係を持つボーン階層を定義する（Unity humanoid に寄せると後段が楽）。
- 三角測量で得た3D点列（カメラ座標系）を、Blender ネイティブな Z-up メートル世界へ変換し、
  build_fbx.py が読む中間JSONドキュメントを組み立てる。

座標変換の方針(v1):
  入力はOpenCVカメラ座標 (+X右, +Y下, +Z前方)。これを Blender 世界 (+X右, +Y前, +Z上) へ
  (x, y, z)_cam -> (x, z, -y)_blender と写す（右手系を保ったまま立たせる）。
  FBXエクスポータが Blender→ターゲット(Unity=Yアップ等)の最終変換を担うので、
  ここでは「Blenderで正しく立っている」状態を作ることを目標にする。
  厳密な床合わせ・前方向の固定は今後の課題(TODO)。
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

# MediaPipe Pose の33ランドマーク名（インデックス順。公式定義に一致させること）
MEDIAPIPE_POSE_NAMES: list[str] = [
    "nose",
    "left_eye_inner",
    "left_eye",
    "left_eye_outer",
    "right_eye_inner",
    "right_eye",
    "right_eye_outer",
    "left_ear",
    "right_ear",
    "mouth_left",
    "mouth_right",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_pinky",
    "right_pinky",
    "left_index",
    "right_index",
    "left_thumb",
    "right_thumb",
    "left_hip",
    "right_hip",
    "left_knee",
    "right_knee",
    "left_ankle",
    "right_ankle",
    "left_heel",
    "right_heel",
    "left_foot_index",
    "right_foot_index",
]

# 中点などから合成する関節（MediaPipeに直接の点が無いもの）
SYNTHESIZED_NAMES: list[str] = ["hips", "spine", "chest", "neck", "head"]

# 全関節名（33 + 合成5）。中間ドキュメントの points 配列はこの順に並ぶ。
ALL_JOINT_NAMES: list[str] = MEDIAPIPE_POSE_NAMES + SYNTHESIZED_NAMES


class Bone(NamedTuple):
    """1本のボーン定義。head/tail は関節名、parent はボーン名（rootは None）。"""

    name: str
    head: str
    tail: str
    parent: str | None


# Unity humanoid に寄せたボーン階層。head→tail の向きでボーンを張る。
BONES: list[Bone] = [
    # 体幹（hips がルート＝ルートモーションを持つ）
    Bone("hips", "hips", "spine", None),
    Bone("spine", "spine", "chest", "hips"),
    Bone("chest", "chest", "neck", "spine"),
    Bone("neck", "neck", "head", "chest"),
    Bone("head", "head", "nose", "neck"),
    # 左腕
    Bone("left_clavicle", "chest", "left_shoulder", "chest"),
    Bone("left_upper_arm", "left_shoulder", "left_elbow", "left_clavicle"),
    Bone("left_forearm", "left_elbow", "left_wrist", "left_upper_arm"),
    Bone("left_hand", "left_wrist", "left_index", "left_forearm"),
    # 右腕
    Bone("right_clavicle", "chest", "right_shoulder", "chest"),
    Bone("right_upper_arm", "right_shoulder", "right_elbow", "right_clavicle"),
    Bone("right_forearm", "right_elbow", "right_wrist", "right_upper_arm"),
    Bone("right_hand", "right_wrist", "right_index", "right_forearm"),
    # 左脚（pelvis は hips から股関節へつなぐ連結ボーン）
    Bone("left_pelvis", "hips", "left_hip", "hips"),
    Bone("left_thigh", "left_hip", "left_knee", "left_pelvis"),
    Bone("left_shin", "left_knee", "left_ankle", "left_thigh"),
    Bone("left_foot", "left_ankle", "left_foot_index", "left_shin"),
    # 右脚
    Bone("right_pelvis", "hips", "right_hip", "hips"),
    Bone("right_thigh", "right_hip", "right_knee", "right_pelvis"),
    Bone("right_shin", "right_knee", "right_ankle", "right_thigh"),
    Bone("right_foot", "right_ankle", "right_foot_index", "right_shin"),
]


def _idx(name: str) -> int:
    return MEDIAPIPE_POSE_NAMES.index(name)


def synthesize_joints(points_3d: NDArray[np.float64]) -> NDArray[np.float64]:
    """(T,33,3) の点列に合成関節(hips,spine,chest,neck,head)を足し、(T,38,3) を返す。"""
    points_3d = np.asarray(points_3d, dtype=np.float64)
    if points_3d.ndim != 3 or points_3d.shape[1] < 33:
        raise ValueError(f"想定外の形状です: {points_3d.shape} (期待 (T,33,3))")

    l_hip = points_3d[:, _idx("left_hip")]
    r_hip = points_3d[:, _idx("right_hip")]
    l_sho = points_3d[:, _idx("left_shoulder")]
    r_sho = points_3d[:, _idx("right_shoulder")]
    l_ear = points_3d[:, _idx("left_ear")]
    r_ear = points_3d[:, _idx("right_ear")]

    hips = (l_hip + r_hip) / 2.0
    neck = (l_sho + r_sho) / 2.0
    spine = hips + (neck - hips) * (1.0 / 3.0)
    chest = hips + (neck - hips) * (2.0 / 3.0)
    head = (l_ear + r_ear) / 2.0

    synth = np.stack([hips, spine, chest, neck, head], axis=1)  # (T,5,3)
    return np.concatenate([points_3d, synth], axis=1)  # (T,38,3)


def camera_to_blender_world(points: NDArray[np.float64], scale: float = 1.0) -> NDArray[np.float64]:
    """OpenCVカメラ座標 (x右,y下,z前) → Blender世界 (x右,y前,z上)。(x,y,z)->(x,z,-y)。

    注意: この変換は「カメラ1のY軸＝真下（重力）」を仮定している。机/モニタ上のWebカメラは
    被写体へ向けて俯角（前下がり）＋わずかなロールを持つのが普通なので、この仮定のままだと
    直立した被写体がその角度ぶん前傾・斜めに復元される。対地姿勢の補正は estimate_up_vector /
    level_to_upright で行う（リグ全体の向きの問題で、キャリブの再投影誤差とは独立）。
    """
    points = np.asarray(points, dtype=np.float64)
    x = points[..., 0]
    y = points[..., 1]
    z = points[..., 2]
    out = np.stack([x, z, -y], axis=-1) * float(scale)
    return out


def estimate_up_vector(
    points_world: NDArray[np.float64], joint_names: list[str]
) -> NDArray[np.float64]:
    """ワールド座標の点列(T,J,3)から被写体の「上」方向（鉛直）を推定する。

    各フレームで体軸 normalize(neck-hips) と脚軸 normalize(hips-ankle_mid) を合成し、
    時間方向の中央値を取る。直立が支配的な撮影では重力方向に一致する。ヨー回転モーションでも
    回転軸＝鉛直なので上方向は安定して残る（前後・左右の傾きだけが平均で打ち消される）。

    必要関節（hips/neck/左右ankle）が無い・退化する場合は既定の +Z を返す。
    """
    points = np.asarray(points_world, dtype=np.float64)
    idx = {n: i for i, n in enumerate(joint_names)}
    needed = ("hips", "neck", "left_ankle", "right_ankle")
    if points.ndim != 3 or any(n not in idx for n in needed):
        return np.array([0.0, 0.0, 1.0])

    hips = points[:, idx["hips"]]
    neck = points[:, idx["neck"]]
    ankle_mid = (points[:, idx["left_ankle"]] + points[:, idx["right_ankle"]]) / 2.0

    def _unit(v: NDArray[np.float64]) -> NDArray[np.float64]:
        n = np.linalg.norm(v, axis=1)
        ok = n > 1e-9
        out = np.zeros_like(v)
        out[ok] = v[ok] / n[ok][:, None]
        return out

    up_per_frame = _unit(neck - hips) + _unit(hips - ankle_mid)  # (T,3)
    up = np.median(up_per_frame, axis=0)
    norm = float(np.linalg.norm(up))
    if norm < 1e-9:
        return np.array([0.0, 0.0, 1.0])
    return up / norm


def level_to_upright(
    points_world: NDArray[np.float64], up: NDArray[np.float64]
) -> NDArray[np.float64]:
    """推定した上方向 up が +Z に一致するよう全点(T,J,3)を最小回転させる（対地姿勢の補正）。

    俯角・ロールでカメラが傾いていると直立した被写体が前傾・斜めに復元されるので、被写体の
    上方向を鉛直(+Z)へ立て直す。up×(+Z) を軸にした最小回転（Rodrigues）で、剛体回転なので
    関節間距離は保存される（ヨー＝水平向きには触らない）。
    """
    points = np.asarray(points_world, dtype=np.float64)
    up = np.asarray(up, dtype=np.float64).reshape(3)
    n = float(np.linalg.norm(up))
    if n < 1e-9:
        return points
    up = up / n
    target = np.array([0.0, 0.0, 1.0])
    axis = np.cross(up, target)
    s = float(np.linalg.norm(axis))
    c = float(np.dot(up, target))
    if s < 1e-9:
        # すでに整列(c≈1) か 反平行(c≈-1)。反平行は X 軸まわり180°で立て直す。
        if c > 0:
            return points
        flip = np.array([[1.0, 0.0, 0.0], [0.0, -1.0, 0.0], [0.0, 0.0, -1.0]])
        return points @ flip.T
    axis = axis / s
    k = np.array(
        [
            [0.0, -axis[2], axis[1]],
            [axis[2], 0.0, -axis[0]],
            [-axis[1], axis[0], 0.0],
        ]
    )
    rot = np.eye(3) + s * k + (1.0 - c) * (k @ k)  # Rodrigues の回転行列
    return points @ rot.T


def ground_to_floor(
    points_world: NDArray[np.float64],
    joint_names: list[str],
    *,
    contact_percentile: float = 10.0,
) -> NDArray[np.float64]:
    """足が床(z=0)に接地するよう全点(T,J,3)を鉛直方向へ平行移動する。

    前提: すでに level_to_upright で上方向が +Z に立っていること。床の高さは
    「各フレームで最も低い足の点の z」の低パーセンタイル値とする。
    - 最小ではなく低パーセンタイルにするのは、検出ノイズの下振れスパイクを拾わないため。
    - 片足を上げるフレームは per-frame 最小が高く出るので、低パーセンタイルが自然と
      「接地している瞬間の足の高さ」＝床に一致する（ジャンプ中心の動きでは床が下がる）。

    水平(x,y)には触らない剛体平行移動なので関節間距離・ルートモーションは保存される。
    足関節が無い場合は入力をそのまま返す。
    """
    points = np.asarray(points_world, dtype=np.float64)
    if points.ndim != 3:
        return points
    idx = {n: i for i, n in enumerate(joint_names)}
    # 接地判定に使う足の点（つま先・かかと・くるぶし）。低いものほど床に近い。
    candidates = (
        "left_foot_index",
        "right_foot_index",
        "left_heel",
        "right_heel",
        "left_ankle",
        "right_ankle",
    )
    cols = [idx[c] for c in candidates if c in idx]
    if not cols:
        return points
    foot_z = points[:, cols, 2]  # (T,k)
    per_frame_min = foot_z.min(axis=1)  # 各フレームで最も低い足の高さ
    floor = float(np.percentile(per_frame_min, contact_percentile))
    out = points.copy()
    out[..., 2] -= floor
    return out


def build_fbx_document(
    points_3d: NDArray[np.float64],
    fps: float,
    *,
    scale: float = 1.0,
    up_axis: str = "Y",
) -> dict:
    """三角測量結果(33点)→ build_fbx.py が読むFBX中間ドキュメント(dict)を作る。

    Args:
        points_3d: (T,33,3) カメラ座標系の3D点列。
        fps: フレームレート。
        scale: 出力スケール（1.0=メートル）。
        up_axis: FBXエクスポート時の上方向 "Y"(Unity標準) または "Z"。

    Returns:
        {fps, up_axis, scale, joints, bones, frames} の辞書。
        frames[i] = {"t": 秒, "points": [[x,y,z], ... ALL_JOINT_NAMES 順]}（Blender世界座標）。
    """
    points_3d = np.asarray(points_3d, dtype=np.float64)
    extended = synthesize_joints(points_3d)  # (T,38,3)
    world = camera_to_blender_world(extended, scale=scale)  # Blender Z-up

    t_len = world.shape[0]
    frames = [
        {"t": (i / fps) if fps else 0.0, "points": world[i].tolist()} for i in range(t_len)
    ]
    bones = [
        {"name": b.name, "head": b.head, "tail": b.tail, "parent": b.parent} for b in BONES
    ]
    return {
        "fps": float(fps),
        "up_axis": up_axis,
        "scale": float(scale),
        "joints": ALL_JOINT_NAMES,
        "bones": bones,
        "frames": frames,
    }
