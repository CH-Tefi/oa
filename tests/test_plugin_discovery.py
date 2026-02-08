from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.plugin_discovery import discover_plugins


class _FakeDist:
    name = "oa-plugin-example"
    version = "1.2.3"


class _FakeEP:
    def __init__(self, name: str, value: str) -> None:
        self.name = name
        self.value = value
        self.dist = _FakeDist()

    def load(self):
        return object()


class _Selectable:
    def __init__(self, items):
        self._items = items

    def select(self, **kwargs):
        group = kwargs.get("group")
        if group == "oa.modules":
            return self._items
        return []


def test_discover_plugins_maps_entry_points(monkeypatch) -> None:
    eps = [_FakeEP("archiver_plugin", "pkg.archiver:create_module")]

    monkeypatch.setattr(
        "oa_core.plugin_discovery.metadata.entry_points",
        lambda: _Selectable(eps),
    )

    discovered = discover_plugins()
    assert "archiver_plugin" in discovered
    spec = discovered["archiver_plugin"]
    assert spec.module_id == "archiver_plugin"
    assert spec.import_path == "pkg.archiver:create_module"
    assert spec.distribution_name == "oa-plugin-example"
    assert spec.distribution_version == "1.2.3"


def test_discover_plugins_handles_legacy_mapping(monkeypatch) -> None:
    eps = [_FakeEP("archiver_plugin", "pkg.archiver:create_module")]
    legacy = {"oa.modules": eps}

    monkeypatch.setattr(
        "oa_core.plugin_discovery.metadata.entry_points",
        lambda: legacy,
    )

    discovered = discover_plugins()
    assert list(discovered.keys()) == ["archiver_plugin"]
