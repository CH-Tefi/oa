from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import report_exit_code, validate_all


def test_validate_config_strict_treats_warnings_as_non_zero(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text('{"enabled_modules":[],"unknown_key":true}\n', encoding="utf-8")

    report = validate_all(config_dir, strict=False)
    assert report.errors == []
    assert report.warnings != []
    assert report_exit_code(report, strict=False) == 0
    assert report_exit_code(report, strict=True) == 1
