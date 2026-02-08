from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.logging_setup import setup_logging
from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_module_log_level_override_and_reload(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "oa.log"
    setup_logging(
        {
            "logging": {
                "level_default": "INFO",
                "console_enabled": False,
                "file_enabled": True,
                "file_path": str(log_path),
                "rotation": {"type": "time", "when": "midnight"},
                "retention_days": 7,
            }
        }
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    archiver_cfg = config_dir / "archiver.json"
    archiver_cfg.write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 10, "log_level": "DEBUG"}\n',
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )
    manager = ModuleManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    manager.load_module("archiver")

    assert logging.getLogger("oa").getEffectiveLevel() == logging.INFO
    assert logging.getLogger("oa.module.archiver").level == logging.DEBUG

    archiver_cfg.write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 10, "log_level": "WARNING"}\n',
        encoding="utf-8",
    )
    manager.reload_config("archiver")
    assert logging.getLogger("oa.module.archiver").level == logging.WARNING
    manager.stop_all()
