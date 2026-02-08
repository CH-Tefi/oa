from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.utils import read_json


def test_state_schema_default_added_for_legacy_state(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "schema_mod.py").write_text(
        """
from oa_core.module_base import BaseModule

class SchemaMod(BaseModule):
    module_id = "schema_mod"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return dict(cfg)
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "schema_mod.json").write_text("{}\n", encoding="utf-8")
    legacy_state = {
        "installed_version": "0.9.0",
        "installed_date": "2026-02-07",
        "last_upgrade_ts": 0.0,
        "module_state": {"x": 1},
    }
    (state_dir / "schema_mod.json").write_text(json.dumps(legacy_state), encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="schema_mod", class_name="SchemaMod", config_file="schema_mod.json"))

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.schema_mod", None)
    try:
        manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
        status = manager.status("schema_mod")
        assert status["state_schema_version"] == 1
        state_after = read_json(state_dir / "schema_mod.json", {})
        assert state_after["state_schema_version"] == 1
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.schema_mod", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
