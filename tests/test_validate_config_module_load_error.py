from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import report_exit_code, validate_all
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_validate_config_module_load_error(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text('{"enabled_modules":["archiver"]}\n', encoding="utf-8")
    (config_dir / "archiver.json").write_text('{"interval_seconds":1.0}\n', encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.archiver", None)
    try:
        report = validate_all(config_dir, strict=False, registry=registry)
        assert report.ok is False
        assert report_exit_code(report, strict=False) == 2
        assert any("module import failed" in err for err in report.modules["archiver"].errors)
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.archiver", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
