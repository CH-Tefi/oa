from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import report_exit_code, validate_all
from oa_core.plugin_discovery import PluginSpec
from oa_core.versioning import CompatibilityResult


class _Loader:
    def load(self):
        raise RuntimeError("should not be called for incompatible plugin")


def test_validate_config_plugin_incompatible(monkeypatch, tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text(
        '{"enabled_modules":["archiver_plugin"],"modules":{"sources":{"archiver_plugin":"plugin"}}}\n',
        encoding="utf-8",
    )
    (config_dir / "archiver_plugin.json").write_text("{}\n", encoding="utf-8")

    spec = PluginSpec(
        module_id="archiver_plugin",
        entry_point_name="archiver_plugin",
        import_path="fake.plugin:create_module",
        loader=_Loader(),
        plugin_metadata={
            "plugin_id": "archiver_plugin",
            "plugin_version": "1.0.0",
            "requires_oa": ">=9.0,<10.0",
            "requires_module_api": "==1",
            "capabilities": [],
        },
        compatibility=CompatibilityResult(
            ok=False,
            reason="requires_oa mismatch: plugin requires '>=9.0,<10.0', running OA is '1.0.0'",
        ),
    )

    monkeypatch.setattr(
        "oa_core.config_validator.discover_plugins",
        lambda group="oa.modules": {"archiver_plugin": spec},
    )

    report = validate_all(config_dir, strict=False)
    assert report.ok is False
    assert report_exit_code(report, strict=False) == 2
    assert any("plugin incompatible" in err for err in report.modules["archiver_plugin"].errors)
