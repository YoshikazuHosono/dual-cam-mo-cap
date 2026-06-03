"""Blender 連携（サブプロセス起動）。

重要(ライセンス): ここは MIT 側のコードだが `import bpy` はしない。
Blender は外部実行ファイルとして subprocess で呼ぶだけ（GPL を分離するため）。
中間JSONを一時ファイルに書き、build_fbx.py を Blender に実行させ、FBX を受け取る。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from glob import glob
from pathlib import Path

from .config import build_fbx_script, build_retarget_fbx_script

# build_fbx.py が成功時に標準出力へ出すマーカー
_OK_MARKER = "DUALCAM_FBX_OK"


def find_blender(explicit: str | None = None) -> str | None:
    """Blender 実行ファイルを解決する。

    優先順: 引数 > 環境変数 BLENDER_PATH > PATH上の `blender` > OS別の代表的インストール先。
    見つからなければ None。
    """
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("BLENDER_PATH")
    if env:
        candidates.append(env)

    which = shutil.which("blender")
    if which:
        candidates.append(which)

    # OS別の代表的な場所（新しいバージョンを優先するため降順ソート）
    if sys.platform.startswith("win"):
        candidates += sorted(
            glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"), reverse=True
        )
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Blender.app/Contents/MacOS/Blender",
        ]
    else:  # linux
        candidates += [
            "/usr/bin/blender",
            "/usr/local/bin/blender",
            str(Path.home() / ".local/bin/blender"),
        ]

    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def run_build_fbx(
    document: dict,
    output_path: str | Path,
    *,
    blender_path: str | None = None,
    timeout_sec: int = 300,
) -> Path:
    """中間ドキュメントを Blender に渡して FBX を生成する。

    Args:
        document: skeleton.build_fbx_document() の戻り値。
        output_path: 出力FBXパス。
        blender_path: Blender実行ファイル（未指定なら自動解決）。
        timeout_sec: サブプロセスのタイムアウト。

    Returns:
        生成された FBX のパス。

    Raises:
        FileNotFoundError: Blender が見つからない。
        RuntimeError: Blender 実行が失敗した。
    """
    blender = find_blender(blender_path)
    if not blender:
        raise FileNotFoundError(
            "Blender が見つかりません。BLENDER_PATH を設定するか、PATH を通してください。"
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    script = build_fbx_script()

    # 中間JSONを一時ファイルへ
    with tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8"
    ) as tmp:
        json.dump(document, tmp)
        tmp_path = tmp.name

    try:
        proc = subprocess.run(
            [
                blender,
                "--background",
                "--python",
                str(script),
                "--",
                "--input",
                tmp_path,
                "--output",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    ok = proc.returncode == 0 and _OK_MARKER in proc.stdout
    if not ok:
        tail = (proc.stdout[-1500:] + "\n" + proc.stderr[-1500:]).strip()
        raise RuntimeError(f"Blender でのFBX生成に失敗しました (code={proc.returncode}):\n{tail}")
    if not output_path.exists():
        raise RuntimeError("Blender は成功を報告しましたが、FBXファイルが見つかりません。")
    return output_path


def run_build_retarget_fbx(
    document: dict,
    model_path: str | Path,
    model_kind: str,
    output_path: str | Path,
    *,
    blender_path: str | None = None,
    timeout_sec: int = 300,
) -> Path:
    """動きドキュメント＋モデルを Blender に渡し、キャラ焼き込み FBX を生成する（Stage 2）。

    Args:
        document: build_tpose_fbx_document() の戻り値に "bone_map" を足したもの。
        model_path: 読み込むモデルファイル（VRM は事前に .glb 拡張子へリネームしておくこと）。
        model_kind: "gltf" か "fbx"（build_retarget_fbx.py のインポータ種別）。
        output_path: 出力FBXパス。
        blender_path: Blender実行ファイル（未指定なら自動解決）。
        timeout_sec: サブプロセスのタイムアウト。

    Returns:
        生成された FBX のパス。

    Raises:
        FileNotFoundError: Blender が見つからない。
        RuntimeError: Blender 実行が失敗した。
    """
    blender = find_blender(blender_path)
    if not blender:
        raise FileNotFoundError(
            "Blender が見つかりません。BLENDER_PATH を設定するか、PATH を通してください。"
        )

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    script = build_retarget_fbx_script()

    with tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8"
    ) as tmp:
        json.dump(document, tmp)
        tmp_path = tmp.name

    try:
        proc = subprocess.run(
            [
                blender,
                "--background",
                "--python",
                str(script),
                "--",
                "--input",
                tmp_path,
                "--model",
                str(model_path),
                "--model-kind",
                model_kind,
                "--output",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    ok = proc.returncode == 0 and _OK_MARKER in proc.stdout
    if not ok:
        tail = (proc.stdout[-1500:] + "\n" + proc.stderr[-1500:]).strip()
        raise RuntimeError(
            f"Blender でのキャラ焼き込みFBX生成に失敗しました (code={proc.returncode}):\n{tail}"
        )
    if not output_path.exists():
        raise RuntimeError("Blender は成功を報告しましたが、FBXファイルが見つかりません。")
    return output_path
