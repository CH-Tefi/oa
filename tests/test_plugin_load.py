from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_base import BaseModule
from oa_core.module_manager import ModuleManager
from oa_core.plugin_discovery import PluginSpec
from oa_core.registry import ModuleRegistry
from oa_core.versioning import CompatibilityResult


class _Loader:
    def __init__(self, factory):
        self._factory = factory

    def load(self):
        return self._factory


class _PluginModule(BaseModule):
    module_id = "archiver_plugin"
    version = "0.1.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return {"interval_seconds": float(cfg.get("interval_seconds", 0.01))}


def test_plugin_module_enable(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver_plugin.json").write_text('{"interval_seconds": 0.01}\n', encoding="utf-8")

    def create_module(*, module_id, runtime, config):
        module = _PluginModule()
        module.module_id = module_id
        module.set_runtime(runtime)
        module.reload_config(config)
        return module

    spec = PluginSpec(
        module_id="archiver_plugin",
        entry_point_name="archiver_plugin",
        import_path="fake.plugin:create_module",
        loader=_Loader(create_module),
        distribution_name="fake-plugin",
        distribution_version="1.0.0",
        plugin_metadata={
            "plugin_id": "archiver_plugin",
            "plugin_version": "1.0.0",
            "requires_oa": ">=1.0,<2.0",
            "requires_module_api": "==1",
            "capabilities": [],
        },
        compatibility=CompatibilityResult(ok=True, reason=""),
    )

    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"archiver_plugin": spec},
    )

    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"archiver_plugin": "plugin"},
    )

    status = manager.enable_module("archiver_plugin")
    assert status["enabled"] is True
    assert status["running"] is True
    assert status["source"]["type"] == "plugin"
    assert status["source"]["distribution"] == "fake-plugin"

    manager.stop_all()
