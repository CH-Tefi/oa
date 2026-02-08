from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleRegistry


def test_boot_core_only_has_zero_feature_modules(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()

    manager = CommunicationManager(registry=ModuleRegistry(), config_dir=config_dir, state_dir=state_dir)
    try:
        payload = manager.execute("status")
        assert "core" in payload
        assert payload["core"]["count"] > 0
        assert payload["features"]["installed"] == 0
        assert payload["features"]["enabled"] == 0
        assert payload["features"]["running"] == 0
        assert "feature modules: 0 installed, 0 enabled, 0 running" == payload["message"]
    finally:
        manager.stop_all()
        manager.runtime.close()
