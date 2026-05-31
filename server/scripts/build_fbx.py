"""Blender 内で実行される FBX 生成スクリプト（独立・GPL隔離）。

重要(ライセンス):
  `blender --background --python build_fbx.py -- --input X --output Y` でサブプロセス実行される。
  サーバー本体(MITコード)はこれを import しない。連携はファイルと標準入出力・終了コードのみ。

方式(Unity Humanoid 対応):
  バインド姿勢 = 正準T-pose（humanoid.build_tpose_fbx_document が算出した rest）。
  アニメ = 各フレーム、各ボーンの世界Y軸を撮影方向に合わせるFK回転を、親→子順に
  pose_bone.matrix で設定（update で子が更新後の親を読む）→ rotation/location をキー化。
  head ボーンは rest のまま（撮影の head→nose 方向だとお辞儀するため）。

入力JSON: {fps, up_axis, joints, bones:[{name,parent,head_joint,tail_joint,rest_head,rest_tail}],
           frames:[{points:[[x,y,z] ... joints順]}], head_bone}
出力: --output へ FBX。成功時 "DUALCAM_FBX_OK <path>"、失敗時 "DUALCAM_FBX_ERROR <msg>"。
"""

import argparse
import json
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
    fps = int(round(float(doc.get("fps", 30.0)))) or 30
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
            if name == head_bone:
                continue  # 頭は rest 維持
            pb = arm_obj.pose.bones[name]
            hp = Vector(pts[jidx[b["head_joint"]]])
            tp = Vector(pts[jidx[b["tail_joint"]]])
            d = tp - hp
            if d.length < 1e-6:
                continue
            d.normalize()
            rest_q = pb.bone.matrix_local.to_quaternion()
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

    # head は rest(identity) を全フレームにキー化して固定
    if head_bone:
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
