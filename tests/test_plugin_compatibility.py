from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.exceptions import ModuleLoadError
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


class _CompatPluginModule(BaseModule):
    module_id = "compat_plugin"
    version = "0.1.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return dict(cfg)


def _make_spec(compatibility: CompatibilityResult) -> PluginSpec:
    def create_module(*, module_id, runtime, config):
        module = _CompatPluginModule()
        module.module_id = module_id
        module.set_runtime(runtime)
        module.reload_config(config)
        return module

    return PluginSpec(
        module_id="compat_plugin",
        entry_point_name="compat_plugin",
        import_path="fake.compat:create_module",
        loader=_Loader(create_module),
        plugin_metadata={
            "plugin_id": "compat_plugin",
            "plugin_version": "0.1.0",
            "requires_oa": ">=1.0,<2.0",
            "requires_module_api": "==1",
            "capabilities": [],
        },
        compatibility=compatibility,
    )


def test_plugin_incompatible_requires_oa(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "compat_plugin.json").write_text("{}\n", encoding="utf-8")

    spec = _make_spec(
        CompatibilityResult(
            ok=False,
            reason="requires_oa mismatch: plugin requires '>=2.0,<3.0', running OA is '1.0.0'",
        )
    )
    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"compat_plugin": spec},
    )

    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"compat_plugin": "plugin"},
    )

    with pytest.raises(ModuleLoadError, match="requires_oa mismatch"):
        manager.enable_module("compat_plugin")

    status = manager.status()
    assert status["compat_plugin"]["compatibility"]["ok"] is False
    assert "requires_oa" in status["compat_plugin"]["compatibility"]["reason"]


def test_plugin_incompatible_requires_module_api(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "compat_plugin.json").write_text("{}\n", encoding="utf-8")

    spec = _make_spec(
        CompatibilityResult(
            ok=False,
            reason="requires_module_api mismatch: plugin requires '==2', running module API is '1'",
        )
    )
    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"compat_plugin": spec},
    )

    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"compat_plugin": "plugin"},
    )

    with pytest.raises(ModuleLoadError, match="requires_module_api mismatch"):
        manager.enable_module("compat_plugin")


def test_plugin_compatible_loads(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "compat_plugin.json").write_text("{}\n", encoding="utf-8")

    spec = _make_spec(CompatibilityResult(ok=True, reason=""))
    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"compat_plugin": spec},
    )

    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"compat_plugin": "plugin"},
    )

    status = manager.enable_module("compat_plugin")
    assert status["running"] is True
    assert status["compatibility"]["ok"] is True
    manager.stop_all()
