"""ロギング設定。サーバーとフロントのログを1ファイルに集約して調査しやすくする。

出力先:
- コンソール（uvicorn と同じターミナル）
- ファイル server/data/logs/dualcam.log（ローテーション付き）

フロントエンドのエラー/イベントは POST /log 経由で同じファイルに [frontend] として記録される。
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .config import data_dir

_configured = False
ROOT_LOGGER = "dualcam"


def setup_logging() -> None:
    """親ロガー 'dualcam' にコンソール＋ファイルハンドラを一度だけ取り付ける。"""
    global _configured
    if _configured:
        return
    logs_dir = data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(ROOT_LOGGER)
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s")

    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    logger.addHandler(stream)

    file_handler = RotatingFileHandler(
        logs_dir / "dualcam.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)

    logger.propagate = False  # ルートロガーへの二重出力を防ぐ
    _configured = True
    logger.info("logging initialized -> %s", logs_dir / "dualcam.log")


def get_logger(name: str = "") -> logging.Logger:
    """'dualcam'（または 'dualcam.<name>'）の子ロガーを返す。初回に設定を行う。"""
    setup_logging()
    return logging.getLogger(ROOT_LOGGER if not name else f"{ROOT_LOGGER}.{name}")
