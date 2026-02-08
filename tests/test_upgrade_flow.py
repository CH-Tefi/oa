from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.utils import read_json


def _write_module(path: Path, version: str) -> None:
    path.write_text(
        f"""
from __future__ import annotations
from typing import Any
from oa_core.module_base import BaseModule

class DynamicModule(BaseModule):
    module_id = "dynamic"
    version = "{version}"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self._state = {{}}

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return {{"interval_seconds": float(cfg.get("interval_seconds", 0.01))}}

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            pass

    def upgrade(self, from_version: str, to_version: str, context: Any) -> None:
        self._state["upgraded_from"] = from_version
        self._state["upgraded_to"] = to_version

    def export_state(self) -> dict[str, Any]:
        return dict(self._state)

    def import_state(self, state: dict[str, Any]) -> None:
        self._state = dict(state)
""".strip()
        + "\n",
        encoding="utf-8",
    )


def test_upgrade_flow_updates_persistent_state(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    module_path = pkg_dir / "dynamic.py"
    _write_module(module_path, "1.0.0")

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "dynamic.json").write_text('{"interval_seconds": 0.01}\n', encoding="utf-8")

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.dynamic", None)
    try:
        registry = ModuleRegistry()
        registry.register(
            ModuleDefinition(
                module_id="dynamic",
                class_name="DynamicModule",
                config_file="dynamic.json",
            )
        )
        manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
        manager.enable_module("dynamic")
        manager.disable_module("dynamic")

        time.sleep(1.1)
        _write_module(module_path, "1.1.0")

        status = manager.upgrade_module("dynamic")
        assert status["version"] == "1.1.0"
        state_data = read_json(state_dir / "dynamic.json", {})
        assert state_data["installed_version"] == "1.1.0"
        assert state_data["last_upgrade_ts"] > 0
        assert state_data["module_state"]["upgraded_from"] == "1.0.0"
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.dynamic", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
