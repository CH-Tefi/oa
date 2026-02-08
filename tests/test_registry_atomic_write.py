from __future__ import annotations

import json
import sys
from pathlib import Path

import oa_core.utils as utils

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.registry import RegistryStore


def test_registry_save_is_atomic_and_valid_json(tmp_path: Path, monkeypatch) -> None:
    registry_path = tmp_path / "state" / "registry.json"
    replace_calls: list[tuple[str, str]] = []
    original_replace = utils.os.replace

    def tracking_replace(src: str, dst: str) -> None:
        replace_calls.append((src, dst))
        original_replace(src, dst)

    monkeypatch.setattr(utils.os, "replace", tracking_replace)

    store = RegistryStore(registry_path, enabled=True, persist_interval_seconds=0)
    store.update_module("archiver", enabled=True, running=True, installed_version="1.0.0")
    store.flush()

    assert replace_calls, "expected atomic os.replace to be used"
    with registry_path.open("r", encoding="utf-8") as file_obj:
        payload = json.load(file_obj)
    assert payload["modules"]["archiver"]["enabled"] is True

    leftovers = [path for path in registry_path.parent.iterdir() if path.name.startswith("registry.json.")]
    assert leftovers == []
