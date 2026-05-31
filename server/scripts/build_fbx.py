"""Blender 内で実行される FBX 生成スクリプト（独立・GPL隔離）。

重要(ライセンス):
  `blender --background --python build_fbx.py -- --input X --output Y` でサブプロセス実行される。
  サーバー本体(MITコード)はこれを import しない。連携はファイルと標準入出力・終了コードのみ。

方式(Unity Humanoid 対応):
  バインド姿勢 = 正準T-pose（humanoid.build_tpose_fbx_document が算出した rest）。
  アニメ = 各フレーム、各ボーンの世界Y軸を撮影方向に合わせるFK回転を、親→子順に
  pose_bone.matrix で設定（update で子が更新後の親を読む）→ rotation/location をキー化。
  head ボーンは「中立向き＝撮影中の head→nose 方向の中央値」を基準に、各フレームの
  そこからのズレ(うなずき/首振り)だけを乗せる（中立では rest のまま＝お辞儀しない）。

入力JSON: {fps, up_axis, joints, bones:[{name,parent,head_joint,tail_joint,rest_head,rest_tail}],
           frames:[{points:[[x,y,z] ... joints順]}], head_bone}
出力: --output へ FBX。成功時 "DUALCAM_FBX_OK <path>"、失敗時 "DUALCAM_FBX_ERROR <msg>"。
"""

import argparse
import json
import statistics
import sys
import traceback

import bpy  # noqa: E402  Blender内でのみ解決
from mathutils import Matrix, Quaternion, Vector

OK_MARKER = "DUALCAM_FBX_OK"
Y_AXIS = Vector((0.0, 1.0, 0.0))


def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    argv = argv[argv.index("--") + 1 :] if "--" in argv else []
    p = argparse.ArgumentParser(description="DualCam MoCap FBX builder (Blender)")
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    return p.parse_args(argv)


def _build_armature(bones: list[dict]) -> "bpy.types.Object":
    """rest(T-pose) のエッジボーンからアーマチュアを作る。アーマチュアは原点・無回転。"""
    arm_data = bpy.data.armatures.new("DualCamArmature")
    arm_obj = bpy.data.objects.new("DualCamMoCap", arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm_data.edit_bones
    created = {}
    for b in bones:
        e = ebs.new(b["name"])
        head = Vector(b["rest_head"])
        tail = Vector(b["rest_tail"])
        if (tail - head).length < 1e-4:
            tail = head + Vector((0.0, 0.0, 0.05))
        e.head = head
        e.tail = tail
        created[b["name"]] = e
    for b in bones:
        if b["parent"]:
            created[b["name"]].parent = created[b["parent"]]
            created[b["name"]].use_connect = False
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def _median_head_dir(frames: list, jidx: dict, bones: list, head_bone: str | None):
    """撮影全体の head→nose 方向の中央値（単位ベクトル, 世界座標）。求まらなければ None。

    これを頭の「中立向き」とし、各フレームのこれからのズレ(うなずき/首振り)だけを回転として
    乗せる。rest方向(+Z)を基準にすると中立でも頭がお辞儀してしまうため。
    """
    if not head_bone:
        return None
    hb = next((b for b in bones if b["name"] == head_bone), None)
    if hb is None:
        return None
    xs, ys, zs = [], [], []
    for fr in frames:
        pts = fr["points"]
        d = Vector(pts[jidx[hb["tail_joint"]]]) - Vector(pts[jidx[hb["head_joint"]]])
        if d.length > 1e-9:
            d.normalize()
            xs.append(d.x)
            ys.append(d.y)
            zs.append(d.z)
    if not xs:
        return None
    m = Vector((statistics.median(xs), statistics.median(ys), statistics.median(zs)))
    return m.normalized() if m.length > 1e-9 else None


def _smoothed_head_dirs(frames: list, jidx: dict, hb: dict | None, fps: int):
    """各フレームの head→nose 方向(単位ベクトル, 世界座標)を平滑して返す。欠損は None。

    頭の向きは nose 検出がブレやすく、回転モーション中に過敏に揺れる(グワングワン)。
    他ボーンは triangulate 側で平滑済みだが、head 方向ベクトルは未平滑だったので
    ここで一段ローパスをかける。録画後のオフライン処理なので前後対称窓で平滑し、
    位相遅れ(うなずきが遅れて出る)を出さない。
    """
    if hb is None:
        return None
    raw: list = []
    for fr in frames:
        pts = fr["points"]
        d = Vector(pts[jidx[hb["tail_joint"]]]) - Vector(pts[jidx[hb["head_joint"]]])
        raw.append(d.normalized() if d.length > 1e-9 else None)
    n = len(raw)
    half = max(1, int(round(fps / 6.0)))  # 30fps→±5フレームの対称窓
    out: list = []
    for i in range(n):
        acc = Vector((0.0, 0.0, 0.0))
        cnt = 0
        for j in range(max(0, i - half), min(n, i + half + 1)):
            if raw[j] is not None:
                acc += raw[j]
                cnt += 1
        out.append(acc.normalized() if cnt and acc.length > 1e-9 else None)
    return out


def main() -> None:
    args = _parse_args()
    with open(args.input, "r", encoding="utf-8") as f:
        doc = json.load(f)

    joints: list[str] = doc["joints"]
    jidx = {n: i for i, n in enumerate(joints)}
    bones: list[dict] = doc["bones"]
    frames: list[dict] = doc["frames"]
    if not frames:
        raise ValueError("frames が空です")
    head_bone = doc.get("head_bone")
    head_median_dir = _median_head_dir(frames, jidx, bones, head_bone)
    fps = int(round(float(doc.get("fps", 30.0)))) or 30
    # head 方向は nose 検出由来で揺れやすいので平滑(ローパス)した系列を使う
    _hb = next((b for b in bones if b["name"] == head_bone), None) if head_bone else None
    head_dirs = _smoothed_head_dirs(frames, jidx, _hb, fps)
    up_axis = str(doc.get("up_axis", "Y"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = len(frames)
    try:
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
    except Exception:
        pass

    arm_obj = _build_armature(bones)
    for b in bones:
        arm_obj.pose.bones[b["name"]].rotation_mode = "QUATERNION"

    # 子を持つボーン（更新が必要）を判定
    child_count: dict[str, int] = {}
    for b in bones:
        if b["parent"]:
            child_count[b["parent"]] = child_count.get(b["parent"], 0) + 1

    # アーマチュアは原点・無回転なので pose_bone.matrix(=オブジェクト空間) は世界座標と一致
    prev_q: dict[str, Quaternion] = {}  # 前フレームの各ボーン回転（半球連続化用）
    for fi, frame in enumerate(frames):
        sf = fi + 1
        pts = frame["points"]
        for b in bones:
            name = b["name"]
            is_head = name == head_bone
            if is_head and head_median_dir is None:
                continue  # 中立向きが取れない時だけ rest 維持
            pb = arm_obj.pose.bones[name]
            hp = Vector(pts[jidx[b["head_joint"]]])
            tp = Vector(pts[jidx[b["tail_joint"]]])
            if is_head:
                # 頭は平滑済みの方向を使う(生のnose方向はグワングワン揺れる)
                d = head_dirs[fi] if head_dirs is not None else None
                if d is None:
                    continue
            else:
                d = tp - hp
                if d.length < 1e-6:
                    continue
                d.normalize()
            rest_q = pb.bone.matrix_local.to_quaternion()
            if is_head:
                # 頭は rest方向(+Z)でなく中立向き(median)からのズレだけ乗せる＝お辞儀しない
                world_q = head_median_dir.rotation_difference(d) @ rest_q
            else:
                rest_y = (rest_q @ Y_AXIS).normalized()
                world_q = rest_y.rotation_difference(d) @ rest_q  # 世界Y軸を撮影方向dへ
            loc = hp if name == "Hips" else pb.matrix.translation  # Hipsはルート移動
            pb.matrix = Matrix.Translation(loc) @ world_q.to_matrix().to_4x4()
            if child_count.get(name, 0) > 0:
                bpy.context.view_layer.update()  # 子が更新後の親を読めるように
            # クォータニオン連続化: q と -q は同じ回転だが、前フレームと反対半球だと補間が
            # 大回りして180°ポップ/ジンバル的破綻に見える（360°ヨー回転で顕著）。符号を揃える。
            cur = pb.rotation_quaternion.copy()
            prev = prev_q.get(name)
            if prev is not None and cur.dot(prev) < 0.0:
                cur = cur * -1.0
                pb.rotation_quaternion = cur
            prev_q[name] = cur
            pb.keyframe_insert("rotation_quaternion", frame=sf)
            pb.keyframe_insert("location", frame=sf)

    # 中立向きが取れない場合のみ head を rest(identity) で全フレーム固定キー化
    if head_bone and head_median_dir is None:
        hb = arm_obj.pose.bones[head_bone]
        hb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0, 0.0))
        hb.location = Vector((0.0, 0.0, 0.0))
        for fi in range(len(frames)):
            hb.keyframe_insert("rotation_quaternion", frame=fi + 1)
            hb.keyframe_insert("location", frame=fi + 1)

    scene.frame_set(1)

    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj
    if up_axis.upper() == "Z":
        axis_up, axis_forward = "Z", "Y"
    else:
        axis_up, axis_forward = "Y", "-Z"
    bpy.ops.export_scene.fbx(
        filepath=args.output,
        use_selection=True,
        object_types={"ARMATURE"},
        add_leaf_bones=False,
        bake_anim=True,
        bake_anim_use_all_actions=False,
        bake_anim_use_nla_strips=False,
        axis_forward=axis_forward,
        axis_up=axis_up,
        global_scale=1.0,
        apply_unit_scale=True,
        primary_bone_axis="Y",
        secondary_bone_axis="X",
    )
    print(f"{OK_MARKER} {args.output}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"DUALCAM_FBX_ERROR {exc}")
        traceback.print_exc()
        sys.exit(1)
