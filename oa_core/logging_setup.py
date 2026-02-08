"""Central logging setup for OA runtime."""

from __future__ import annotations

import logging
import time
from logging.handlers import RotatingFileHandler, TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from .utils import ensure_dir


def parse_log_level(value: Any, default: int) -> int:
    """Parse a log level value; fallback to default on invalid input."""

    if value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        level = getattr(logging, value.upper(), None)
        if isinstance(level, int):
            return level
    logging.getLogger("oa").warning("invalid log level '%s', fallback to default", value)
    return default


def setup_logging(global_cfg: dict[str, Any]) -> None:
    """Configure root logging handlers with shared format and rotation."""

    logging_cfg = dict(global_cfg.get("logging") or {})
    default_level = parse_log_level(
        logging_cfg.get("level_default", global_cfg.get("log_level", "INFO")),
        logging.INFO,
    )

    format_str = str(logging_cfg.get("format", "%(asctime)s %(levelname)s %(name)s: %(message)s"))
    utc_timestamps = bool(logging_cfg.get("utc_timestamps", False))
    formatter = logging.Formatter(format_str)
    if utc_timestamps:
        formatter.converter = time.gmtime

    root = logging.getLogger()
    root.setLevel(logging.NOTSET)

    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    handlers: list[logging.Handler] = []

    if bool(logging_cfg.get("console_enabled", True)):
        console_handler = logging.StreamHandler()
        console_handler.setLevel(parse_log_level(logging_cfg.get("console_level", "INFO"), default_level))
        console_handler.setFormatter(formatter)
        handlers.append(console_handler)

    if bool(logging_cfg.get("file_enabled", True)):
        file_path = Path(str(logging_cfg.get("file_path", "logs/oa.log")))
        ensure_dir(file_path.parent)
        retention_days = int(logging_cfg.get("retention_days", 14))
        rotation_cfg = dict(logging_cfg.get("rotation") or {"type": "time", "when": "midnight"})
        rotation_type = str(rotation_cfg.get("type", "time")).lower()

        if rotation_type == "size":
            max_bytes = int(rotation_cfg.get("max_bytes", 10 * 1024 * 1024))
            backup_count = int(rotation_cfg.get("backup_count", retention_days))
            file_handler: logging.Handler = RotatingFileHandler(
                file_path,
                maxBytes=max_bytes,
                backupCount=backup_count,
                encoding="utf-8",
            )
        else:
            when = str(rotation_cfg.get("when", "midnight"))
            file_handler = TimedRotatingFileHandler(
                file_path,
                when=when,
                interval=1,
                backupCount=retention_days,
                encoding="utf-8",
                utc=utc_timestamps,
            )
        file_handler.setLevel(default_level)
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    for handler in handlers:
        root.addHandler(handler)

    logging.getLogger("oa").setLevel(default_level)
