from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import report_exit_code, validate_all
from oa_core.registry import ModuleRegistry


def test_validate_config_bad_json(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text('{"enabled_modules": ["archiver"\n', encoding="utf-8")

    report = validate_all(config_dir, strict=False, registry=ModuleRegistry())
    assert report.ok is False
    assert report_exit_code(report, strict=False) == 2
    assert any("invalid JSON syntax" in err for err in report.errors)
