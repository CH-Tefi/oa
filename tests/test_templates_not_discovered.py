from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.exceptions import ModuleLoadError
from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleRegistry


def test_templates_package_not_discovered_when_local_disabled(tmp_path: Path) -> None:
    templates_pkg = tmp_path / "templates"
    templates_mod = templates_pkg / "modules"
    templates_mod.mkdir(parents=True)
    (templates_pkg / "__init__.py").write_text("\n", encoding="utf-8")
    (templates_mod / "__init__.py").write_text("\n", encoding="utf-8")
    (templates_mod / "demo.py").write_text(
        """
from oa_core.module_base import BaseModule

class DemoModule(BaseModule):
    module_id = "demo"
    version = "1.0.0"
    version_date = "2026-02-08"
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "demo.json").write_text("{}\n", encoding="utf-8")

    sys.path.insert(0, str(tmp_path))
    try:
        manager = ModuleManager(
            registry=ModuleRegistry(),
            config_dir=config_dir,
            state_dir=state_dir,
            local_modules_cfg={"enabled": False, "package": "templates.modules"},
            module_sources={"demo": "auto"},
        )
        with pytest.raises(ModuleLoadError, match="no module source found"):
            manager.load_module("demo")
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
