"""ダミーデータでE2E（合成モーション → 三角測量 → FBX）を実行する確認用スクリプト。

実機カメラ不要。クローン直後に「自分の環境でBlender経由のFBX出力まで通るか」を確かめる用途。
使い方:
    python server/scripts/demo_dummy_export.py --out out/dummy_mocap.fbx

注意(ライセンス): これは MIT 側のスクリプト。Blender は app.blender 経由でサブプロセス起動する
（bpy は import しない）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# server/ をパスに追加して app パッケージを import できるようにする
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import blender  # noqa: E402
from app.core import humanoid, synthetic, triangulate  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="DualCam MoCap ダミーE2Eデモ")
    ap.add_argument("--out", default="out/dummy_mocap.fbx", help="出力FBXパス")
    ap.add_argument("--frames", type=int, default=90, help="生成フレーム数")
    ap.add_argument("--fps", type=float, default=30.0)
    args = ap.parse_args()

    calib = synthetic.make_synthetic_calibration()
    motion = synthetic.synthesize_pose_motion(args.frames, args.fps)
    left, right = synthetic.motion_to_landmark_frames(motion, calib, args.fps)

    pts = triangulate.reconstruct_sequence(
        left, right, calib.P1, calib.P2, calib.image_size
    )
    print(f"[1/2] 三角測量で復元: {pts.shape} (T, 関節, xyz)")

    # 本番の /export/fbx と同じ Unity Humanoid 経路（T-poseバインド＋FK回転）で書き出す
    doc = humanoid.build_tpose_fbx_document(pts, args.fps)
    found = blender.find_blender()
    if not found:
        print("[!] Blender が見つかりません。BLENDER_PATH を設定してください。", file=sys.stderr)
        return 2
    print(f"[2/2] Blender でFBX生成中... ({found})")
    out = blender.run_build_fbx(doc, args.out)
    print(f"[OK] FBX を書き出しました: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
