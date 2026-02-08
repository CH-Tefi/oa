from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import validate_all
def test_deprecation_warning_for_legacy_socket_keys(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text(
        '{"enabled_modules":[],"socket_path":"state/oa.sock"}\n',
        encoding="utf-8",
    )

    report = validate_all(config_dir, strict=False)
    warnings = report.main.warnings
    assert any("deprecated key socket_path" in warning for warning in warnings)
