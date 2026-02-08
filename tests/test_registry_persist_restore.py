from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_registry_persist_and_restore_enabled_module(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 10}\n',
        encoding="utf-8",
    )

    module_registry = ModuleRegistry()
    module_registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )

    registry_cfg = {
        "enabled": True,
        "path": "state/registry.json",
        "persist_interval_seconds": 0,
    }
    manager = ModuleManager(
        registry=module_registry,
        config_dir=config_dir,
        state_dir=state_dir,
        registry_cfg=registry_cfg,
    )
    enabled = manager.enable_module("archiver")
    assert enabled["enabled"] is True
    assert enabled["running"] is True

    registry_file = state_dir / "registry.json"
    payload = manager.registry_store.snapshot()
    assert registry_file.exists()
    assert payload["modules"]["archiver"]["enabled"] is True

    module = manager.get_loaded_module("archiver")
    assert module is not None
    module.stop()
    manager.runtime.close()

    manager2 = ModuleManager(
        registry=module_registry,
        config_dir=config_dir,
        state_dir=state_dir,
        registry_cfg=registry_cfg,
    )
    restored = manager2.restore_enabled_modules()
    assert restored == ["archiver"]
    status = manager2.status("archiver")
    assert status["enabled"] is True
    assert status["running"] is True

    manager2.stop_all()
    manager2.runtime.close()
