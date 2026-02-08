"""Example plugin module distributed via Python entry points."""

from __future__ import annotations

import logging
import time
from typing import Any

from oa_core.module_base import BaseModule

PLUGIN_METADATA = {
    "plugin_id": "archiver_plugin",
    "plugin_version": "0.1.0",
    "requires_oa": ">=1.0,<2.0",
    "requires_module_api": "==1",
    "capabilities": ["archiver.snapshot"],
}


def get_plugin_metadata() -> dict[str, Any]:
    return dict(PLUGIN_METADATA)


class ExampleArchiverPluginModule(BaseModule):
    """Simple plugin module with heartbeat and event emission."""

    module_id = "archiver_plugin"
    version = "0.1.0"
    version_date = "2026-02-08"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._ticks = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        interval = float(cfg.get("interval_seconds", 1.0))
        if interval <= 0:
            raise ValueError("interval_seconds must be > 0")
        return {"interval_seconds": interval}

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            cycle_start = time.perf_counter()
            self._ticks += 1
            self.heartbeat(ok=True)
            self.inc_counter("ticks")
            self.emit("archiver.snapshot", {"ticks": self._ticks})
            self.set_cycle_time((time.perf_counter() - cycle_start) * 1000.0)

    def export_state(self) -> dict[str, Any]:
        return {"ticks": self._ticks}

    def import_state(self, state: dict[str, Any]) -> None:
        self._ticks = int(state.get("ticks", 0))


def create_module(*, module_id: str, runtime: Any, config: dict[str, Any]) -> BaseModule:
    """Factory used by OA entry-point discovery."""

    module = ExampleArchiverPluginModule()
    module.module_id = module_id
    module.set_runtime(runtime)
    module.reload_config(config)
    return module
