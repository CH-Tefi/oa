from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.runtime import OARuntime


def _write_reload_module(path: Path) -> None:
    path.write_text(
        """
from __future__ import annotations
from typing import Any
from oa_core.module_base import BaseModule

class ReloadModModule(BaseModule):
    module_id = "reloadmod"
    version = "1.0.0"
    version_date = "2026-02-08"

    def __init__(self) -> None:
        super().__init__()
        self.start_calls = 0
        self.stop_calls = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        return {
            "interval_seconds": float(cfg.get("interval_seconds", 0.01)),
            "mode": str(cfg.get("mode", "a")),
            "log_level": str(cfg.get("log_level", "INFO")),
        }

    def diff_config(self, old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
        changed = sorted([k for k in set(old.keys()) | set(new.keys()) if old.get(k) != new.get(k)])
        return {
            "changed_keys": changed,
            "requires_restart": "mode" in changed,
            "reason": "mode changed" if "mode" in changed else "live change",
        }

    def start(self) -> None:
        self.start_calls += 1
        super().start()

    def stop(self) -> None:
        self.stop_calls += 1
        super().stop()

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            self.heartbeat(ok=True)
""".strip()
        + "\n",
        encoding="utf-8",
    )


def test_reload_granularity_live_vs_restart(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    module_file = pkg_dir / "reloadmod.py"
    _write_reload_module(module_file)

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    cfg_path = config_dir / "reloadmod.json"
    cfg_path.write_text(
        '{"interval_seconds": 0.01, "mode": "a", "log_level": "INFO"}\n',
        encoding="utf-8",
    )

    runtime = OARuntime({"event_bus": {"enabled": False}, "services": {"async_call": False}})
    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.reloadmod", None)
    try:
        registry = ModuleRegistry()
        registry.register(
            ModuleDefinition(
                module_id="reloadmod",
                class_name="ReloadModModule",
                config_file="reloadmod.json",
            )
        )
        manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir, runtime=runtime)
        manager.enable_module("reloadmod")
        module = manager.get_loaded_module("reloadmod")
        assert module is not None
        assert module.start_calls == 1
        assert module.stop_calls == 0

        cfg_path.write_text(
            '{"interval_seconds": 0.01, "mode": "a", "log_level": "DEBUG"}\n',
            encoding="utf-8",
        )
        reload_live = manager.reload_config("reloadmod")
        assert reload_live["config_reload"]["requires_restart"] is False
        assert module.start_calls == 1
        assert module.stop_calls == 0

        cfg_path.write_text(
            '{"interval_seconds": 0.01, "mode": "b", "log_level": "DEBUG"}\n',
            encoding="utf-8",
        )
        reload_restart = manager.reload_config("reloadmod")
        assert reload_restart["config_reload"]["requires_restart"] is True
        assert module.start_calls == 2
        assert module.stop_calls >= 1
        manager.stop_all()
    finally:
        runtime.close()
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.reloadmod", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
