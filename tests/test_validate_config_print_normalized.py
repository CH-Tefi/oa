from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import render_report, validate_all
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_validate_config_print_normalized(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "archiver.py").write_text(
        """
from oa_core.module_base import BaseModule

class ArchiverModule(BaseModule):
    module_id = "archiver"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return {
            "interval_seconds": float(cfg.get("interval_seconds", 1.0)),
            "max_batch_size": int(cfg.get("max_batch_size", 100)),
        }
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text('{"enabled_modules":["archiver"]}\n', encoding="utf-8")
    (config_dir / "archiver.json").write_text('{"interval_seconds":0.25}\n', encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.archiver", None)
    try:
        report = validate_all(config_dir, strict=False, registry=registry)
        output = render_report(report, print_normalized=True)
        assert "normalized:" in output
        assert '"max_batch_size": 100' in output
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.archiver", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
