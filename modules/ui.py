"""UI placeholder module with simple API state."""

from __future__ import annotations

import logging
from typing import Any

from oa_core.module_base import BaseModule


class UIModule(BaseModule):
    """Placeholder for future UI integration."""

    module_id = "ui"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._views: list[str] = []

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        default_view = str(cfg.get("default_view", "dashboard"))
        return {"default_view": default_view}

    def run(self) -> None:
        while not self._stop_event.wait(1.0):
            continue

    def register_view(self, view_name: str) -> None:
        if view_name not in self._views:
            self._views.append(view_name)

    def export_state(self) -> dict[str, Any]:
        return {"views": list(self._views)}

    def import_state(self, state: dict[str, Any]) -> None:
        self._views = [str(name) for name in state.get("views", [])]
