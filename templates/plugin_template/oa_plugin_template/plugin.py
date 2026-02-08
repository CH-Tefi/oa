"""Template plugin module for Order Assistant entry point distribution."""

from __future__ import annotations

import logging
import time
from typing import Any

from oa_core.module_base import BaseModule

PLUGIN_METADATA = {
    "plugin_id": "my_module",
    "plugin_version": "0.1.0",
    "requires_oa": ">=1.0,<2.0",
    "requires_module_api": "==1",
    "capabilities": ["events"],
}


def get_plugin_metadata() -> dict[str, Any]:
    """Optional metadata provider consumed by OA plugin discovery."""

    return dict(PLUGIN_METADATA)


class TemplatePluginModule(BaseModule):
    """Minimal plugin module with heartbeat and event emission."""

    module_id = "my_module"
    version = "0.1.0"
    version_date = "2026-02-08"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        interval_seconds = float(cfg.get("interval_seconds", 1.0))
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be > 0")
        return {
            "interval_seconds": interval_seconds,
            "log_level": str(cfg.get("log_level", "INFO")),
        }

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            cycle_start = time.perf_counter()
            self.heartbeat(ok=True)
            self.inc_counter("ticks")
            self.emit("plugin.tick", {"module_id": self.module_id})
            self.set_cycle_time((time.perf_counter() - cycle_start) * 1000.0)


def create_module(*, module_id: str, runtime: Any, config: dict[str, Any]) -> BaseModule:
    """Entry point factory used by OA plugin loader."""

    module = TemplatePluginModule()
    module.module_id = module_id
    module.set_runtime(runtime)
    module.reload_config(config)
    return module
