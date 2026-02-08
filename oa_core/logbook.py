"""Lightweight event journal writer and reader."""

from __future__ import annotations

import fnmatch
import json
import threading
import time
from pathlib import Path
from typing import Any

from .utils import ensure_dir


class LogbookWriter:
    """Thread-safe JSONL writer with simple retention policies."""

    def __init__(
        self,
        path: Path,
        *,
        max_lines: int = 5000,
        retention_days: float | None = None,
        flush_each_write: bool = True,
        trim_every: int = 50,
    ) -> None:
        self.path = path
        self.max_lines = max(1, int(max_lines))
        self.retention_days = retention_days
        self.flush_each_write = flush_each_write
        self.trim_every = max(1, int(trim_every))
        self._lock = threading.RLock()
        self._writes_since_trim = 0
        ensure_dir(self.path.parent)

    def append(self, entry: dict[str, Any]) -> None:
        line = json.dumps(entry, sort_keys=True)
        with self._lock:
            ensure_dir(self.path.parent)
            with self.path.open("a", encoding="utf-8") as file_obj:
                file_obj.write(line)
                file_obj.write("\n")
                if self.flush_each_write:
                    file_obj.flush()
            self._writes_since_trim += 1
            if self._writes_since_trim >= self.trim_every:
                self._writes_since_trim = 0
                self.trim()

    def trim(self) -> None:
        if not self.path.exists():
            return
        now = time.time()
        cutoff_ts = None
        if self.retention_days is not None:
            cutoff_ts = now - (float(self.retention_days) * 86400.0)

        with self._lock:
            with self.path.open("r", encoding="utf-8") as file_obj:
                lines = file_obj.readlines()

            parsed: list[dict[str, Any]] = []
            for line in lines:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    parsed.append(json.loads(stripped))
                except json.JSONDecodeError:
                    continue

            if cutoff_ts is not None:
                parsed = [entry for entry in parsed if float(entry.get("ts", 0.0)) >= cutoff_ts]

            if len(parsed) > self.max_lines:
                parsed = parsed[-self.max_lines :]

            ensure_dir(self.path.parent)
            with self.path.open("w", encoding="utf-8") as file_obj:
                for entry in parsed:
                    file_obj.write(json.dumps(entry, sort_keys=True))
                    file_obj.write("\n")


class LogbookReader:
    """Read and filter logbook entries."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def tail(
        self,
        n: int = 100,
        *,
        module_id: str | None = None,
        event: str | None = None,
        since_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        if n <= 0:
            return []
        entries = self._read_all()
        out: list[dict[str, Any]] = []
        for entry in entries:
            if module_id and str(entry.get("module_id") or "") != module_id:
                continue
            if event and not fnmatch.fnmatch(str(entry.get("event_type") or ""), event):
                continue
            if since_ts is not None and float(entry.get("ts", 0.0)) < float(since_ts):
                continue
            out.append(entry)
        return out[-n:]

    def _read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        entries: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as file_obj:
            for line in file_obj:
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    entries.append(parsed)
        return entries
