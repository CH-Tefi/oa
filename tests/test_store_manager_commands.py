from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleRegistry


class _FakeStore:
    def __init__(self) -> None:
        self.installed_calls: list[tuple[str, str | None]] = []
        self.removed: list[str] = []

    def list_modules(self, *, refresh: bool = False):
        return {
            "repo_url": "https://dev.example/oa-store.git",
            "branch": "main",
            "modules": [
                {
                    "module_id": "mqtt",
                    "version": "1.2.0",
                    "description": "MQTT bridge",
                    "path": "plugins/mqtt",
                    "installable": True,
                    "package_name": "oa-mqtt",
                }
            ],
            "count": 1,
            "refresh": refresh,
        }

    def install_module(self, module_id: str, *, ref: str | None = None):
        self.installed_calls.append((module_id, ref))
        return {
            "module_id": module_id,
            "package_name": f"oa-{module_id}",
            "version": "1.2.0",
            "source_ref": ref or "origin/main",
            "source_commit": "deadbeef",
            "install_mode": "wheel",
        }

    def upgrade_module(self, module_id: str, current_version: str):
        if current_version == "1.2.0":
            return {
                "module_id": module_id,
                "updated": True,
                "from_version": "1.2.0",
                "to_version": "1.3.0",
                "source_ref": "v1.3.0",
                "install": {
                    "module_id": module_id,
                    "package_name": f"oa-{module_id}",
                    "version": "1.3.0",
                    "source_ref": "v1.3.0",
                    "source_commit": "beadfeed",
                },
            }
        return {
            "module_id": module_id,
            "updated": False,
            "installed_version": current_version,
            "store_version": current_version,
            "source_ref": "v1.3.0",
        }

    def module_metadata_at_ref(self, module_id: str, ref: str):
        raise AssertionError("not expected in this test")

    def remove_module(self, package_name: str):
        self.removed.append(package_name)


def test_store_install_upgrade_and_installed_registry(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()

    manager = CommunicationManager(
        registry=ModuleRegistry(),
        config_dir=config_dir,
        state_dir=state_dir,
        store_cfg={
            "repo_url": "https://dev.example/oa-store.git",
            "branch": "main",
            "cache_dir": str(tmp_path / "store_cache"),
            "trust": "head",
        },
    )
    manager._git_store = _FakeStore()  # type: ignore[assignment]

    try:
        listed = manager.execute("store_list")
        assert listed["count"] == 1

        installed = manager.execute("store_install", "mqtt", enable=False)
        assert installed["action"] == "store_install"
        assert installed["version"] == "1.2.0"

        installed_list = manager.execute("installed_list")
        assert installed_list["count"] == 1
        assert installed_list["modules"][0]["id"] == "mqtt"

        upgraded = manager.execute("store_upgrade", "mqtt")
        assert upgraded["updated"] is True
        assert upgraded["to_version"] == "1.3.0"
    finally:
        manager.stop_all()
        manager.runtime.close()
