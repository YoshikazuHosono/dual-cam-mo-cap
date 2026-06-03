"""サーバー設定とパス解決（環境変数・既定値）。"""

from __future__ import annotations

import os
from pathlib import Path

# server/ ディレクトリ（このファイルは server/app/config.py）
SERVER_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = SERVER_DIR.parent


def _load_dotenv() -> None:
    """server/.env を読み込む（python-dotenv非依存の軽量実装）。

    既に設定済みの環境変数は上書きしない（実シェルの指定を優先）。
    """
    env_path = SERVER_DIR / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and value:
            os.environ.setdefault(key, value)


_load_dotenv()


def data_dir() -> Path:
    """生成物・キャリブレーション結果の保存先。既定は server/data。"""
    env = os.environ.get("DUALCAM_DATA_DIR")
    d = Path(env) if env else SERVER_DIR / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def calibration_path() -> Path:
    """ステレオキャリブレーション結果の保存先 JSON。"""
    return data_dir() / "calibration.json"


def output_dir() -> Path:
    """FBX 等の出力先。"""
    d = data_dir() / "output"
    d.mkdir(parents=True, exist_ok=True)
    return d


def build_fbx_script() -> Path:
    """Blender が実行する build_fbx.py のパス。"""
    return SERVER_DIR / "scripts" / "build_fbx.py"


def build_retarget_fbx_script() -> Path:
    """Blender が実行する build_retarget_fbx.py（キャラ焼き込み）のパス。"""
    return SERVER_DIR / "scripts" / "build_retarget_fbx.py"


def frontend_dist() -> Path:
    """ビルド済みフロントエンド（存在すれば静的配信する）。"""
    return PROJECT_ROOT / "frontend" / "dist"


def port() -> int:
    return int(os.environ.get("DUALCAM_PORT", "8000"))
