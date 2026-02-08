from __future__ import annotations

import json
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

class MigrUpgradeMod(BaseModule):
    module_id = "migr_upgrade"
    version = "{version}"
    version_date = "2026-02-08"

    def __init__(self) -> None:
        super().__init__()
        self._state = {{}}

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return {{"interval_seconds": float(cfg.get("interval_seconds", 0.01))}}

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            pass

    def migrate_state_schema(self, from_version: int, to_version: int, state: dict[str, Any]) -> dict[str, Any]:
        migrated = dict(state)
        module_state = dict(migrated.get("module_state") or {{}})
        module_state["schema_migrated"] = f"{{from_version}}->{{to_version}}"
        migrated["module_state"] = module_state
        return migrated

    def upgrade(self, from_version: str, to_version: str, context: Any) -> None:
        self._state["old_schema_version"] = context.old_state.get("state_schema_version")
        self._state["old_migration_marker"] = context.old_state.get("module_state", {{}}).get("schema_migrated")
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


def test_upgrade_uses_migrated_state(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    module_path = pkg_dir / "migr_upgrade.py"
    _write_module(module_path, "1.0.0")

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "migr_upgrade.json").write_text('{"interval_seconds": 0.01}\n', encoding="utf-8")
    (state_dir / "migr_upgrade.json").write_text(
        json.dumps(
            {
                "installed_version": "1.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 0.0,
                "module_state": {"x": 1},
            }
        ),
        encoding="utf-8",
    )

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.migr_upgrade", None)
    try:
        registry = ModuleRegistry()
        registry.register(
            ModuleDefinition(
                module_id="migr_upgrade",
                class_name="MigrUpgradeMod",
                config_file="migr_upgrade.json",
            )
        )
        manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
        manager.enable_module("migr_upgrade")
        manager.disable_module("migr_upgrade")
        time.sleep(1.1)
        _write_module(module_path, "1.1.0")
        manager.upgrade_module("migr_upgrade")

        state_after = read_json(state_dir / "migr_upgrade.json", {})
        assert state_after["state_schema_version"] == 1
        assert state_after["module_state"]["old_schema_version"] == 1
        assert state_after["module_state"]["old_migration_marker"] == "0->1"
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.migr_upgrade", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
