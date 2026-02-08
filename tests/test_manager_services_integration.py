from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.runtime import OARuntime


def test_manager_core_services_enable_disable(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 10}\n',
        encoding="utf-8",
    )

    runtime = OARuntime({"event_bus": {"enabled": False}, "services": {"async_call": False}})
    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )
    manager = CommunicationManager(registry=registry, config_dir=config_dir, state_dir=state_dir, runtime=runtime)

    enabled = runtime.services.call("module.enable", module_id="archiver")
    assert enabled["enabled"] is True
    assert enabled["running"] is True

    disabled = runtime.services.call("module.disable", module_id="archiver")
    assert disabled["enabled"] is False

    manager.stop_all()
    runtime.close()
