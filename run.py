#!/usr/bin/env python3
"""DualCam MoCap ワンコマンド起動スクリプト。

使い方:
  python run.py --setup     # 初回: .venv作成・Python依存導入・フロントをビルド
  python run.py             # 起動: ブラウザで http://localhost:8000 を開いて使う
  python run.py --dev       # 起動(自動リロード)。フロントは別途 `npm run dev` 推奨
  python run.py --rebuild   # フロントを編集したとき: 既存distを作り直してから起動
  python run.py --port 9000 # ポート変更

仕組み:
  .venv があれば自動でその Python に入り直して実行する（利用者が環境を意識しないため）。
  フロントの dist が無ければ自動でビルドする（node/npm が必要）。

ライセンス注: 本スクリプトは MIT 側。FBX 出力時は app.blender が外部 Blender を
サブプロセス起動する（bpy は import しない）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SERVER_DIR = ROOT / "server"
FRONTEND_DIR = ROOT / "frontend"
VENV_DIR = ROOT / ".venv"


def venv_python() -> Path:
    """OS別の .venv 内 Python パス。"""
    if sys.platform.startswith("win"):
        return VENV_DIR / "Scripts" / "python.exe"
    return VENV_DIR / "bin" / "python"


def run(cmd: list[str], **kw) -> None:
    print(f"$ {' '.join(cmd)}")
    subprocess.run(cmd, check=True, **kw)


def do_setup() -> None:
    """.venv 作成 → Python依存導入 → フロント依存導入＆ビルド。"""
    print("== セットアップ開始 ==")
    if not VENV_DIR.exists():
        run([sys.executable, "-m", "venv", str(VENV_DIR)])
    vpy = str(venv_python())
    run([vpy, "-m", "pip", "install", "--upgrade", "pip"])
    run([vpy, "-m", "pip", "install", "-r", str(SERVER_DIR / "requirements.txt")])

    npm = shutil.which("npm")
    if npm:
        run([npm, "install", "--prefix", str(FRONTEND_DIR)])
        run([npm, "run", "build", "--prefix", str(FRONTEND_DIR)])
    else:
        print("[!] npm が見つかりません。フロントのビルドをスキップしました。")
        print("    Node.js を入れて `npm install && npm run build`（frontend/）を実行してください。")
    print("== セットアップ完了。`python run.py` で起動できます ==")


def ensure_in_venv(argv: list[str]) -> None:
    """.venv があり、かつ現在の実行Pythonがそれでなければ、.venv のPythonで起動し直す。

    os.exec* は Windows で不安定なため、子プロセスとして起動して待ち、その終了コードで終わる。
    """
    if os.environ.get("DUALCAM_REEXEC") == "1":
        return  # 再実行ループ防止
    vpy = venv_python()
    if vpy.exists() and Path(sys.executable).resolve() != vpy.resolve():
        env = {**os.environ, "DUALCAM_REEXEC": "1"}
        print(f"[i] .venv の Python で起動します: {vpy}")
        sys.exit(subprocess.call([str(vpy), str(ROOT / "run.py"), *argv], env=env))


def ensure_frontend_built(force: bool = False) -> None:
    """frontend/dist が無ければビルドを試みる。force=True なら既存distでも再ビルド。

    force は `--rebuild` 用。フロントを編集したのに dist が古いままだと変更が反映されない
    （配信は dist を見るため）ので、明示フラグで作り直せるようにしている。
    """
    dist = FRONTEND_DIR / "dist"
    if dist.exists() and not force:
        return
    npm = shutil.which("npm")
    if not npm:
        print("[!] frontend/dist が無く npm も見つかりません。UI は配信されません（APIのみ）。")
        print("    `python run.py --setup` か、frontend/ で `npm install && npm run build` を実行してください。")
        return
    if not (FRONTEND_DIR / "node_modules").exists():
        run([npm, "install", "--prefix", str(FRONTEND_DIR)])
    run([npm, "run", "build", "--prefix", str(FRONTEND_DIR)])


def launch(port: int, dev: bool) -> None:
    # server/ を import パスに追加して app.main:app を起動
    sys.path.insert(0, str(SERVER_DIR))
    try:
        import uvicorn  # noqa: PLC0415
    except ImportError:
        print("[!] 依存が未インストールです。先に `python run.py --setup` を実行してください。")
        sys.exit(1)

    url = f"http://localhost:{port}"
    print("\n" + "=" * 52)
    print(f"  DualCam MoCap を起動します → {url}")
    print("  ブラウザでアクセスしてください（カメラ許可が必要）")
    print("=" * 52 + "\n")
    uvicorn.run("app.main:app", host="127.0.0.1", port=port, reload=dev)


def main() -> None:
    ap = argparse.ArgumentParser(description="DualCam MoCap 起動")
    ap.add_argument("--setup", action="store_true", help="初回セットアップ（venv・依存・ビルド）")
    ap.add_argument("--port", type=int, default=int(os.environ.get("DUALCAM_PORT", "8000")))
    ap.add_argument("--dev", action="store_true", help="uvicorn 自動リロード")
    ap.add_argument("--no-build", action="store_true", help="フロントの自動ビルドをしない")
    ap.add_argument("--rebuild", action="store_true", help="既存distでもフロントを再ビルドしてから起動")
    args, _ = ap.parse_known_args()

    if args.setup:
        do_setup()
        return

    # setup以外のフラグを引き継いで再実行
    passthrough = [a for a in sys.argv[1:] if a != "--setup"]
    ensure_in_venv(passthrough)

    if not args.no_build:
        ensure_frontend_built(force=args.rebuild)
    launch(args.port, args.dev)


if __name__ == "__main__":
    main()
