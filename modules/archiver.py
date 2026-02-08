"""Example archiver feature module."""

from __future__ import annotations

import logging
import time
from typing import Any

from oa_core.module_base import BaseModule


class ArchiverModule(BaseModule):
    """Simulated background archiver loop."""

    module_id = "archiver"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._archive_count = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        interval_seconds = float(cfg.get("interval_seconds", 1.0))
        max_batch_size = int(cfg.get("max_batch_size", 100))
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be > 0")
        if max_batch_size <= 0:
            raise ValueError("max_batch_size must be > 0")
        return {
            "interval_seconds": interval_seconds,
            "max_batch_size": max_batch_size,
        }

    def on_load(self) -> None:
        self.service_register(
            "archiver.get_stats",
            self._service_get_stats,
            description="Get archiver stats",
            schema={},
        )

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            cycle_start = time.perf_counter()
            self._archive_count += 1
            self.heartbeat(ok=True)
            self.inc_counter("snapshots_emitted")
            self.emit("archiver.snapshot", {"archive_count": self._archive_count})
            self.set_cycle_time((time.perf_counter() - cycle_start) * 1000.0)

    def upgrade(self, from_version: str, to_version: str, context: Any) -> None:
        self._archive_count = int(context.old_state.get("module_state", {}).get("archive_count", 0))
        self._archive_count += 1
        _ = (from_version, to_version)

    def export_state(self) -> dict[str, Any]:
        return {"archive_count": self._archive_count}

    def import_state(self, state: dict[str, Any]) -> None:
        self._archive_count = int(state.get("archive_count", 0))

    def _service_get_stats(self) -> dict[str, Any]:
        return {"archive_count": self._archive_count}
