from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.utils import read_json


def test_state_schema_module_migration_hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("oa_core.config_store.DEFAULT_STATE_SCHEMA_VERSION", 2)

    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "hook_mod.py").write_text(
        """
from oa_core.module_base import BaseModule

class HookMod(BaseModule):
    module_id = "hook_mod"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return dict(cfg)

    def migrate_state_schema(self, from_version, to_version, state):
        migrated = dict(state)
        data = dict(migrated.get("module_state") or {})
        data["migrated_by_hook"] = f"{from_version}->{to_version}"
        migrated["module_state"] = data
        return migrated
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "hook_mod.json").write_text("{}\n", encoding="utf-8")
    (state_dir / "hook_mod.json").write_text(
        json.dumps(
            {
                "state_schema_version": 1,
                "installed_version": "1.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 0.0,
                "module_state": {"x": 7},
            }
        ),
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="hook_mod", class_name="HookMod", config_file="hook_mod.json"))

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.hook_mod", None)
    try:
        manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
        status = manager.status("hook_mod")
        assert status["state_schema_version"] == 2
        state_after = read_json(state_dir / "hook_mod.json", {})
        assert state_after["state_schema_version"] == 2
        assert state_after["module_state"]["migrated_by_hook"] == "1->2"
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.hook_mod", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
