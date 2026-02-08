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
    module_id = "dual"
    version = "9.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return dict(cfg)


def _clear_module_cache(*names: str) -> None:
    for name in names:
        sys.modules.pop(name, None)


def test_auto_prefers_local_when_local_and_plugin_exist(monkeypatch, tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("\n", encoding="utf-8")
    (pkg_dir / "dual.py").write_text(
        """
from oa_core.module_base import BaseModule

class LocalDualModule(BaseModule):
    module_id = "dual"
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
    (config_dir / "dual.json").write_text("{}\n", encoding="utf-8")

    def create_module(*, module_id, runtime, config):
        module = _PluginModule()
        module.module_id = module_id
        module.set_runtime(runtime)
        module.reload_config(config)
        return module

    spec = PluginSpec(
        module_id="dual",
        entry_point_name="dual",
        import_path="fake.plugin:create_module",
        loader=_Loader(create_module),
        plugin_metadata={
            "plugin_id": "dual",
            "plugin_version": "1.0.0",
            "requires_oa": ">=1.0,<2.0",
            "requires_module_api": "==1",
            "capabilities": [],
        },
        compatibility=CompatibilityResult(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"dual": spec},
    )

    sys.path.insert(0, str(tmp_path))
    old_modules = sys.modules.pop("modules", None)
    _clear_module_cache("modules.dual")
    try:
        manager = ModuleManager(
            registry=ModuleRegistry(),
            config_dir=config_dir,
            state_dir=state_dir,
            module_sources={"dual": "auto"},
        )
        status = manager.enable_module("dual")
        assert status["source"]["type"] == "local"
        assert status["version"] == "1.0.0"
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        _clear_module_cache("modules.dual", "modules")
        if old_modules is not None:
            sys.modules["modules"] = old_modules


def test_auto_uses_plugin_when_local_missing(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "only_plugin.json").write_text("{}\n", encoding="utf-8")

    def create_module(*, module_id, runtime, config):
        module = _PluginModule()
        module.module_id = module_id
        module.version = "2.0.0"
        module.set_runtime(runtime)
        module.reload_config(config)
        return module

    spec = PluginSpec(
        module_id="only_plugin",
        entry_point_name="only_plugin",
        import_path="fake.plugin:create_module",
        loader=_Loader(create_module),
        plugin_metadata={
            "plugin_id": "only_plugin",
            "plugin_version": "1.0.0",
            "requires_oa": ">=1.0,<2.0",
            "requires_module_api": "==1",
            "capabilities": [],
        },
        compatibility=CompatibilityResult(ok=True, reason=""),
    )
    monkeypatch.setattr(
        "oa_core.module_manager.discover_plugins",
        lambda group="oa.modules": {"only_plugin": spec},
    )

    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"only_plugin": "auto"},
    )
    status = manager.enable_module("only_plugin")
    assert status["source"]["type"] == "plugin"
    assert status["version"] == "2.0.0"
    manager.stop_all()
