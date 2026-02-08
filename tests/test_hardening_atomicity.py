from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_store import ConfigStore
from oa_core.registry import RegistryStore
from oa_core.utils import read_json


def test_registry_persist_failure_keeps_existing_file(monkeypatch, tmp_path: Path) -> None:
    registry_path = tmp_path / "state" / "registry.json"
    registry_path.parent.mkdir(parents=True)
    registry_path.write_text(
        json.dumps({"schema_version": 1, "updated_ts": 1.0, "modules": {"archiver": {"enabled": False}}}) + "\n",
        encoding="utf-8",
    )

    store = RegistryStore(registry_path, enabled=True, persist_interval_seconds=0.0)

    def _boom(_path, _payload):
        raise RuntimeError("simulated write crash")

    monkeypatch.setattr("oa_core.registry.atomic_write_json", _boom)
    with pytest.raises(RuntimeError, match="simulated write crash"):
        store.update_module("archiver", enabled=True)

    raw = read_json(registry_path, {})
    assert raw.get("modules", {}).get("archiver", {}).get("enabled") is False
    store_reloaded = RegistryStore(registry_path, enabled=True, persist_interval_seconds=0.0)
    assert store_reloaded.get_module("archiver") is not None


def test_module_state_persist_failure_keeps_existing_file(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    state_path = state_dir / "archiver.json"
    state_path.write_text(
        json.dumps(
            {
                "state_schema_version": 1,
                "installed_version": "1.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 0.0,
                "module_state": {"a": 1},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    store = ConfigStore(config_dir=config_dir, state_dir=state_dir)

    def _boom(_path, _payload):
        raise RuntimeError("simulated state write crash")

    monkeypatch.setattr("oa_core.config_store.atomic_write_json", _boom)
    with pytest.raises(RuntimeError, match="simulated state write crash"):
        store.save_module_state(
            "archiver",
            {
                "state_schema_version": 1,
                "installed_version": "2.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 1.0,
                "module_state": {"a": 2},
            },
        )

    raw = read_json(state_path, {})
    assert raw.get("installed_version") == "1.0.0"
