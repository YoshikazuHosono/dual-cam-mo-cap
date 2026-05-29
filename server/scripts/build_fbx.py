"""Blender 内で実行される FBX 生成スクリプト（独立・GPL隔離）。

重要(ライセンス):
  このファイルは `blender --background --python build_fbx.py -- --input X --output Y` の形で
  Blender のサブプロセス内でのみ実行される。サーバー本体(MITコード)はこれを import しない。
  連携はファイル(JSON/FBX)と標準入出力・終了コードのみ。これにより bpy(GPL) の伝染を避ける。

入力: skeleton.build_fbx_document() が吐く中間JSON。形式は:
  {
    "fps": 30.0, "up_axis": "Y", "scale": 1.0,
    "joints": ["nose", ..., "hips", "spine", "chest", "neck", "head"],
    "bones":  [{"name","head","tail","parent"}, ...],   # head/tail は関節名, parent はボーン名 or null
    "frames": [{"t": 秒, "points": [[x,y,z], ... joints順]}, ...]   # Blender世界座標(Z-up, m)
  }
出力: --output へ FBX を書き出す。成功時に "DUALCAM_FBX_OK <path>" を、失敗時に
  "DUALCAM_FBX_ERROR <msg>" を標準出力へ出し、終了コードで成否を返す。

手法(位置ベースの素朴実装・v1):
  関節ごとにエンプティを置き毎フレームのワールド座標をキーフレーム化 → 各ボーンに
  Copy Location(頭=親関節) + Stretch To(尾=子関節) 制約を付けて関節へ追従させる →
  ビジュアルキーイングでベイク → 制約とエンプティを除去 → FBX 書き出し。
  ※Stretch To でボーンに伸縮(スケール)が乗る。回転のみの厳密リターゲットは今後の課題(TODO)。
"""

import argparse
import json
import sys
import traceback

import bpy  # noqa: E402  (Blender 内でのみ解決される。サーバー本体では import しない)
from mathutils import Vector


def _parse_args() -> argparse.Namespace:
    """`--` 以降の引数だけを取り出してパースする（Blender CLI の慣習）。"""
    argv = sys.argv
    argv = argv[argv.index("--") + 1 :] if "--" in argv else []
    parser = argparse.ArgumentParser(description="DualCam MoCap FBX builder (Blender)")
    parser.add_argument("--input", required=True, help="中間JSONのパス")
    parser.add_argument("--output", required=True, help="出力FBXのパス")
    return parser.parse_args(argv)


def _reset_scene() -> None:
    """シーンを空の状態にリセット（デフォルトのCube/Camera/Lightを除去）。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _create_joint_empties(joints: list[str], frames: list[dict]) -> dict[str, "bpy.types.Object"]:
    """関節ごとにエンプティを作り、毎フレームのワールド座標をキーフレーム化する。"""
    coll = bpy.context.scene.collection
    empties: dict[str, bpy.types.Object] = {}
    for name in joints:
        empty = bpy.data.objects.new(f"J_{name}", None)
        empty.empty_display_type = "PLAIN_AXES"
        empty.empty_display_size = 0.03
        coll.objects.link(empty)
        empties[name] = empty

    for fi, frame in enumerate(frames):
        scene_frame = fi + 1  # Blenderのフレームは1始まり
        pts = frame["points"]
        for ji, name in enumerate(joints):
            empty = empties[name]
            empty.location = Vector(pts[ji])
            empty.keyframe_insert(data_path="location", frame=scene_frame)
    return empties


def _build_armature(
    bones: list[dict], joints: list[str], rest_points: list[list[float]]
) -> "bpy.types.Object":
    """ボーン定義と静止ポーズ(先頭フレーム)からアーマチュアを作る。"""
    name_to_idx = {n: i for i, n in enumerate(joints)}
    arm_data = bpy.data.armatures.new("DualCamArmature")
    arm_obj = bpy.data.objects.new("DualCamMoCap", arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)

    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")

    edit_bones = arm_data.edit_bones
    created: dict[str, "bpy.types.EditBone"] = {}
    for b in bones:
        head = Vector(rest_points[name_to_idx[b["head"]]])
        tail = Vector(rest_points[name_to_idx[b["tail"]]])
        if (tail - head).length < 1e-4:
            tail = head + Vector((0.0, 0.0, 0.05))  # ゼロ長ボーンを回避
        eb = edit_bones.new(b["name"])
        eb.head = head
        eb.tail = tail
        created[b["name"]] = eb

    # 親子付け（use_connect=False: 頭は制約で固定するため接続しない）
    for b in bones:
        if b["parent"]:
            created[b["name"]].parent = created[b["parent"]]
            created[b["name"]].use_connect = False

    bpy.ops.object.mode_set(mode="OBJECT")
    return arm_obj


def _add_follow_constraints(
    arm_obj: "bpy.types.Object",
    bones: list[dict],
    empties: dict[str, "bpy.types.Object"],
) -> None:
    """各ボーンに Copy Location(頭) + Stretch To(尾) を付け、関節エンプティへ追従させる。"""
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="POSE")
    for b in bones:
        pb = arm_obj.pose.bones[b["name"]]
        c_loc = pb.constraints.new("COPY_LOCATION")
        c_loc.target = empties[b["head"]]
        c_stretch = pb.constraints.new("STRETCH_TO")
        c_stretch.target = empties[b["tail"]]
        c_stretch.volume = "NO_VOLUME"  # 伸縮で太さを変えない
    bpy.ops.object.mode_set(mode="OBJECT")


def _bake_and_cleanup(
    arm_obj: "bpy.types.Object",
    empties: dict[str, "bpy.types.Object"],
    frame_end: int,
) -> None:
    """制約駆動のモーションをFKキーフレームへベイクし、制約とエンプティを除去する。"""
    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.select_all(action="SELECT")
    # ビジュアルキーイングで最終見た目を焼き込む（FKの合成計算はBlender任せ）
    bpy.ops.nla.bake(
        frame_start=1,
        frame_end=frame_end,
        step=1,
        only_selected=False,
        visual_keying=True,
        clear_constraints=True,
        clear_parents=False,
        use_current_action=True,
        bake_types={"POSE"},
    )
    bpy.ops.object.mode_set(mode="OBJECT")

    # 追従ターゲットだったエンプティはもう不要
    for empty in empties.values():
        bpy.data.objects.remove(empty, do_unlink=True)


def _export_fbx(arm_obj: "bpy.types.Object", output: str, up_axis: str) -> None:
    """アーマチュアのみを選択して FBX を書き出す。"""
    bpy.ops.object.select_all(action="DESELECT")
    arm_obj.select_set(True)
    bpy.context.view_layer.objects.active = arm_obj

    # データは既に Blender(Z-up, m) なので global_scale=1。エクスポータが対象軸へ変換する。
    if up_axis.upper() == "Z":
        axis_up, axis_forward = "Z", "Y"
    else:  # 既定 Y-up（Unity標準）
        axis_up, axis_forward = "Y", "-Z"

    bpy.ops.export_scene.fbx(
        filepath=output,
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
        use_armature_deform_only=False,
        primary_bone_axis="Y",
        secondary_bone_axis="X",
    )


def main() -> None:
    args = _parse_args()
    with open(args.input, "r", encoding="utf-8") as f:
        doc = json.load(f)

    joints: list[str] = doc["joints"]
    bones: list[dict] = doc["bones"]
    frames: list[dict] = doc["frames"]
    if not frames:
        raise ValueError("frames が空です")
    fps = int(round(float(doc.get("fps", 30.0)))) or 30
    up_axis = str(doc.get("up_axis", "Y"))

    _reset_scene()
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.frame_start = 1
    scene.frame_end = len(frames)

    # io_scene_fbx は既定で有効だが、念のため明示的に有効化（環境差吸収）
    try:
        bpy.ops.preferences.addon_enable(module="io_scene_fbx")
    except Exception:
        pass  # 既に有効/コア同梱なら無視

    empties = _create_joint_empties(joints, frames)
    arm_obj = _build_armature(bones, joints, frames[0]["points"])
    _add_follow_constraints(arm_obj, bones, empties)
    _bake_and_cleanup(arm_obj, empties, frame_end=len(frames))
    _export_fbx(arm_obj, args.output, up_axis)

    print(f"DUALCAM_FBX_OK {args.output}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001  サブプロセスの失敗を呼び出し側へ明示
        print(f"DUALCAM_FBX_ERROR {exc}")
        traceback.print_exc()
        sys.exit(1)
