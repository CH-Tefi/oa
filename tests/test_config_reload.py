from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_reload_config_applies_new_values(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    cfg_path = config_dir / "archiver.json"
    cfg_path.write_text('{"interval_seconds": 0.05, "max_batch_size": 20}\n', encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    manager.enable_module("archiver")
    cfg_path.write_text('{"interval_seconds": 0.01, "max_batch_size": 99}\n', encoding="utf-8")
    manager.reload_config("archiver")

    module = manager.get_loaded_module("archiver")
    assert module is not None
    assert module.get_config()["max_batch_size"] == 99
    assert module.get_config()["interval_seconds"] == 0.01
    manager.stop_all()
