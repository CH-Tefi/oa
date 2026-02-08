from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_manager_load_and_enable_archiver(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 10}\n', encoding="utf-8"
    )

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    status = manager.enable_module("archiver")
    assert status["enabled"] is True
    assert status["running"] is True
    manager.stop_all()
