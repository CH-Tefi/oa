from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.exceptions import ModuleLoadError
from oa_core.module_manager import ModuleManager
from oa_core.plugin_discovery import PluginSpec
from oa_core.registry import ModuleRegistry
from oa_core.versioning import CompatibilityResult


class _Loader:
    def __init__(self, factory):
        self._factory = factory

    def load(self):
        return self._factory


def test_plugin_missing_metadata_rejected(tmp_path: Path, monkeypatch) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "missing_meta.json").write_text("{}\n", encoding="utf-8")

    spec = PluginSpec(
        module_id="missing_meta",
        entry_point_name="missing_meta",
        import_path="x.y:create_module",
        loader=_Loader(lambda **_: object()),
        plugin_metadata=None,
        compatibility=CompatibilityResult(ok=False, reason="missing metadata"),
    )
    monkeypatch.setattr("oa_core.module_manager.discover_plugins", lambda group="oa.modules": {"missing_meta": spec})
    manager = ModuleManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        module_sources={"missing_meta": "plugin"},
    )

    with pytest.raises(ModuleLoadError, match="missing metadata"):
        manager.enable_module("missing_meta")
