from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_enable_disable_repeated_is_stable(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        json.dumps({"interval_seconds": 0.01, "max_batch_size": 10}) + "\n",
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    try:
        for _ in range(4):
            enabled = manager.enable_module("archiver")
            assert enabled["running"] is True
            disabled = manager.disable_module("archiver")
            assert disabled["enabled"] is False
    finally:
        manager.stop_all()
        manager.stop_all()


def test_module_thread_exception_isolated_and_registry_updated(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("\n", encoding="utf-8")
    (pkg_dir / "failing_mod.py").write_text(
        """
from oa_core.module_base import BaseModule

class FailingModule(BaseModule):
    module_id = "failing_mod"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return dict(cfg)

    def run(self):
        raise RuntimeError("intentional loop failure")
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "failing_mod.json").write_text("{}\n", encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(module_id="failing_mod", class_name="FailingModule", config_file="failing_mod.json")
    )

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.failing_mod", None)
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    try:
        manager.enable_module("failing_mod")
        time.sleep(0.05)
        status = manager.status("failing_mod", include_diagnostics=True)
        assert status["running"] is False
        assert status["diagnostics"]["health"] == "error"
        assert "intentional loop failure" in str(status["last_error"])
        registry_entry = manager.registry_store.get_module("failing_mod")
        assert registry_entry is not None
        assert "intentional loop failure" in str(registry_entry.get("last_error"))
        assert isinstance(manager.status(), dict)
    finally:
        manager.stop_all()
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        for key in ("modules.failing_mod", "modules"):
            sys.modules.pop(key, None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg


def test_concurrent_manager_calls_do_not_crash(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        json.dumps({"interval_seconds": 0.01, "max_batch_size": 10, "log_level": "INFO"}) + "\n",
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    manager.enable_module("archiver")

    errors: list[str] = []
    lock = threading.Lock()

    def _worker(kind: str) -> None:
        for _ in range(20):
            try:
                if kind == "status":
                    manager.status()
                elif kind == "reload":
                    manager.reload_config("archiver")
                elif kind == "flip":
                    manager.disable_module("archiver")
                    manager.enable_module("archiver")
            except Exception as exc:
                with lock:
                    errors.append(f"{kind}: {exc}")

    threads = [
        threading.Thread(target=_worker, args=("status",)),
        threading.Thread(target=_worker, args=("reload",)),
        threading.Thread(target=_worker, args=("flip",)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5.0)

    try:
        assert errors == []
        final_status = manager.status("archiver")
        assert final_status["module_id"] == "archiver"
    finally:
        manager.stop_all()
