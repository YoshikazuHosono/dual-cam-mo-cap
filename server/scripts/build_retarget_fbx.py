"""Blender 内で実行される「キャラ焼き込み」FBX 生成スクリプト（独立・GPL隔離）。

Stage 2: 撮影モーションを利用者の3Dモデル(.glb/.gltf/.vrm/.fbx)に焼き込んで
キャラ入りFBXを書き出す。Stage1のライブプレビュー(frontend/src/avatar/retarget.ts)の
FK向き合わせをそのまま Blender に移植したもの。

重要(ライセンス):
  `blender --background --python build_retarget_fbx.py -- --input X --model M --output Y`
  でサブプロセス実行される。サーバー本体(MITコード)はこれを import しない。
  連携はファイルと標準入出力・終了コードのみ。

方式（retarget.ts と同じ。厳密さより破綻しないことを優先）:
  - モデルをインポートし、BoneMap(人体骨名→モデル実骨名)で対応骨を解決する。
  - 駆動するのは「子骨もマップ済みの骨」だけ（14本前後）。末端骨(手/足/頭)は駆動せず
    親に追従(FK)。MediaPipe Pose は指/つま先/鼻方向の検出が弱く、末端を駆動すると
    世界座標で固定され置いてけぼりになるため（Stage1で実証済みの割り切り）。
  - 各骨の rest 方向 r0(モデル実rest) を、撮影方向 d へ最小回転(swing)させて世界姿勢を作り、
    オブジェクト空間へ変換して pose_bone.matrix に設定（親→子順、子の前に view_layer.update）。
  - half-sphere 連続化(符号合わせ)で 360°ヨーの 180°ポップを防ぐ。
  - v1 は in-place（ルート移動なし）。ルートモーション/フットロックは TODO。

入力JSON(--input): build_tpose_fbx_document() の戻り値 ＋ "bone_map":{humanoid骨名: モデル骨名|null}
  {fps, up_axis, joints, bones:[{name,parent,head_joint,tail_joint,group,...}],
   frames:[{points:[[x,y,z] ... joints順]}], head_bone, bone_map}
出力: --output へ FBX。成功時 "DUALCAM_FBX_OK <path>"、失敗時 "DUALCAM_FBX_ERROR <msg>"。

注意(割り切り): アバターの前後向きはモデル次第で鏡像になる場合がある（相対回転転写のため）。
  手首/足首の曲げは出ない（末端は親追従）。詳細は frontend/src/avatar/retarget.ts 参照。
"""

import argparse
import re
import sys
import traceback

try:  # Blender 内でのみ bpy/mathutils が解決する。pytest からは純粋関数だけ import する。
    import bpy
    from mathutils import Matrix, Vector
except ImportError:  # pragma: no cover - Blender 外
    bpy = None
    Matrix = Vector = None

OK_MARKER = "DUALCAM_FBX_OK"
_EPS = 1e-6


# ---- 純粋関数（bpy 不要・pytest で単体テストする） -------------------------------

def normalize_bone_name(name: str) -> str:
    """骨名を比較用に正規化（frontend mapResolver.ts の normalize と同じ規則）。

    小文字化・先頭 mixamorig プレフィクス除去・英数字以外を除去。
    three.js とインポータで命名がブレても拾えるよう、対応解決のフォールバックに使う。
    """
    s = name.lower()
    s = re.sub(r"^mixamorig[:_]?", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def resolve_bone_bindings(
    bone_map: dict, available: list[str]
) -> dict:
    """BoneMap(人体骨名→モデル骨名) を、実際にインポートされた骨名へ解決する。

    1) 完全一致を最優先。2) 無ければ正規化名で一致させる（インポータの命名差を吸収）。
    どちらも当たらなければ None（未対応＝その骨は駆動しない）。

    Returns: {humanoid骨名: 実骨名 or None}
    """
    avail_set = set(available)
    norm_to_raw: dict[str, str] = {}
    for a in available:
        norm_to_raw.setdefault(normalize_bone_name(a), a)
    resolved: dict[str, str | None] = {}
    for humanoid_name, model_name in bone_map.items():
        if not model_name:
            resolved[humanoid_name] = None
            continue
        if model_name in avail_set:
            resolved[humanoid_name] = model_name
        else:
            resolved[humanoid_name] = norm_to_raw.get(normalize_bone_name(model_name))
    return resolved


def child_bone_of(bones: list[dict]) -> dict:
    """各骨の「尻尾側の子骨」を返す（boneMap.ts childBoneOf と同じ規則）。

    子 = 親がBで、その head_joint が B の tail_joint に一致する骨。末端骨は None。
    駆動はこの子骨が存在し、かつ自分と子の両方がマップ済みの骨に限る。
    """
    out: dict[str, str | None] = {}
    for b in bones:
        child = next(
            (
                c["name"]
                for c in bones
                if c["parent"] == b["name"] and c["head_joint"] == b["tail_joint"]
            ),
            None,
        )
        out[b["name"]] = child
    return out


# ---- Blender 実処理 --------------------------------------------------------------

def _parse_args() -> argparse.Namespace:
    argv = sys.argv
    argv = argv[argv.index("--") + 1 :] if "--" in argv else []
    p = argparse.ArgumentParser(description="DualCam MoCap retarget FBX builder (Blender)")
    p.add_argument("--input", required=True, help="動きドキュメントJSON")
    p.add_argument("--model", required=True, help="読み込むモデルファイル")
    p.add_argument(
        "--model-kind", required=True, choices=["gltf", "fbx"], help="インポータ種別"
    )
    p.add_argument("--output", required=True)
    return p.parse_args(argv)


def _import_model(path: str, kind: str) -> "bpy.types.Object":
    """モデルをインポートし、最初に見つかったアーマチュアを返す。

    glTF importer は VRM(=glb) もそのまま読める（VRM拡張は無視され、mesh/skin/骨は入る）。
    """
    before = set(bpy.data.objects)
    if kind == "gltf":
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.import_scene.fbx(filepath=path, automatic_bone_orientation=False)
    new_objs = [o for o in bpy.data.objects if o not in before]
    arm = next((o for o in new_objs if o.type == "ARMATURE"), None)
    if arm is None:
        arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        raise ValueError("モデルにスケルトン(アーマチュア)が見つかりません。リグ付きモデルを使ってください。")
    return arm


def _reset_pose(arm: "bpy.types.Object") -> None:
    """既存のアニメ/ポーズを消して rest 姿勢に戻す（Mixamo FBX 等は自前クリップを含むため）。"""
    arm.animation_data_clear()
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()


def main() -> None:
    import json

    args = _parse_args()
    with open(args.input, "r", encoding="utf-8") as f:
        doc = json.load(f)

    joints: list[str] = doc["joints"]
    jidx = {n: i for i, n in enumerate(joints)}
    bones: list[dict] = doc["bones"]
    frames: list[dict] = doc["frames"]
    if not frames:
        raise ValueError("frames が空です")
    bone_map: dict = doc.get("bone_map") or {}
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

    arm = _import_model(args.model, args.model_kind)
    _reset_pose(arm)

    # BoneMap を実骨名へ解決し、駆動可能な骨を決める（自分と子骨の両方がマップ済み）。
    available = [pb.name for pb in arm.pose.bones]
    resolved = resolve_bone_bindings(bone_map, available)
    children = child_bone_of(bones)
    bone_by_name = {b["name"]: b for b in bones}

    def is_drivable(name: str) -> bool:
        child = children.get(name)
        if not child:
            return False  # 末端骨は駆動しない（親追従）
        return bool(resolved.get(name)) and bool(resolved.get(child))

    drive_order = [b["name"] for b in bones if is_drivable(b["name"])]
    if not drive_order:
        raise ValueError(
            "駆動できる骨がありません。BoneMap が空か、モデル骨名と一致しません。"
        )

    # rest 基準（モデル実rest）を骨ごとに採取する。matrix_local は rest なのでポーズ非依存。
    mw = arm.matrix_world
    arm_q_inv = mw.to_quaternion().inverted()

    def rest_world_head(humanoid_name: str) -> "Vector":
        pb = arm.pose.bones[resolved[humanoid_name]]
        return (mw @ pb.bone.matrix_local).translation

    rest_q0: dict[str, "object"] = {}  # 骨の rest 世界クォータニオン
    rest_dir0: dict[str, "Vector"] = {}  # rest での「骨→子骨」方向（世界）
    for name in list(drive_order):
        pb = arm.pose.bones[resolved[name]]
        r0 = rest_world_head(children[name]) - rest_world_head(name)
        if r0.length < _EPS:
            drive_order.remove(name)  # 退化（重なり骨）は駆動から外す
            continue
        rest_dir0[name] = r0.normalized()
        rest_q0[name] = (mw @ pb.bone.matrix_local).to_quaternion().normalized()

    prev_q: dict[str, object] = {}  # 半球連続化用
    pose_bones = {name: arm.pose.bones[resolved[name]] for name in drive_order}
    keyed = 0  # 挿入したキーフレーム数（診断用。焼き込みが空振りしていないか確認できる）

    for fi, frame in enumerate(frames):
        sf = fi + 1
        pts = frame["points"]
        for name in drive_order:
            b = bone_by_name[name]
            hp = Vector(pts[jidx[b["head_joint"]]])
            tp = Vector(pts[jidx[b["tail_joint"]]])
            d = tp - hp
            if d.length < _EPS:
                continue
            d.normalize()
            pb = pose_bones[name]
            # rest 方向 r0 を撮影方向 d へ最小回転 → 世界姿勢 → アーマチュア空間へ。
            delta = rest_dir0[name].rotation_difference(d)
            world_q = delta @ rest_q0[name]
            rot_obj = arm_q_inv @ world_q
            loc = pb.matrix.translation  # 在place（rest 位置を保つ）
            pb.matrix = Matrix.Translation(loc) @ rot_obj.to_matrix().to_4x4()
            # 子骨が更新後の親世界姿勢を読めるよう毎回更新（確実性優先。実階層と人体階層が
            # ズレる肩等でも取りこぼさない）。
            bpy.context.view_layer.update()
            # 半球連続化: 前フレームと反対半球なら符号反転（180°ポップ防止）。
            cur = pb.rotation_quaternion.copy()
            prev = prev_q.get(name)
            if prev is not None and cur.dot(prev) < 0.0:
                cur = cur * -1.0
                pb.rotation_quaternion = cur
            prev_q[name] = cur
            pb.keyframe_insert("rotation_quaternion", frame=sf)
            keyed += 1

    print(
        f"DUALCAM_RETARGET driven_bones={len(drive_order)} frames={len(frames)} keyframes={keyed}"
    )
    scene.frame_set(1)

    # アーマチュア＋メッシュを選択して FBX 書き出し（mesh/skin を含める）。
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = arm
    if up_axis.upper() == "Z":
        axis_up, axis_forward = "Z", "Y"
    else:
        axis_up, axis_forward = "Y", "-Z"
    bpy.ops.export_scene.fbx(
        filepath=args.output,
        use_selection=True,
        object_types={"ARMATURE", "MESH"},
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
        path_mode="COPY",
        embed_textures=True,
    )
    print(f"{OK_MARKER} {args.output}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"DUALCAM_FBX_ERROR {exc}")
        traceback.print_exc()
        sys.exit(1)
