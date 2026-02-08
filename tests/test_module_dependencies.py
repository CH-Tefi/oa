from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.config_validator import validate_all
from oa_core.exceptions import ModuleLoadError
from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def _write_simple_module(path: Path, class_name: str, module_id: str) -> None:
    path.write_text(
        f"""
from oa_core.module_base import BaseModule

class {class_name}(BaseModule):
    module_id = "{module_id}"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg):
        return {{}}
""".strip()
        + "\n",
        encoding="utf-8",
    )


def test_dependency_start_order_and_enable_chain(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("\n", encoding="utf-8")
    _write_simple_module(pkg_dir / "dep_c.py", "DepCModule", "dep_c")
    _write_simple_module(pkg_dir / "dep_b.py", "DepBModule", "dep_b")
    _write_simple_module(pkg_dir / "dep_a.py", "DepAModule", "dep_a")

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "dep_a.json").write_text("{}\n", encoding="utf-8")
    (config_dir / "dep_b.json").write_text("{}\n", encoding="utf-8")
    (config_dir / "dep_c.json").write_text("{}\n", encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="dep_a", class_name="DepAModule", config_file="dep_a.json"))
    registry.register(ModuleDefinition(module_id="dep_b", class_name="DepBModule", config_file="dep_b.json"))
    registry.register(ModuleDefinition(module_id="dep_c", class_name="DepCModule", config_file="dep_c.json"))

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    for key in ("modules.dep_a", "modules.dep_b", "modules.dep_c"):
        sys.modules.pop(key, None)
    try:
        manager = ModuleManager(
            registry=registry,
            config_dir=config_dir,
            state_dir=state_dir,
            module_dependencies={
                "dep_a": {"requires": ["dep_b"]},
                "dep_b": {"requires": ["dep_c"]},
            },
        )
        assert manager._resolve_start_order(["dep_a"]) == ["dep_c", "dep_b", "dep_a"]
        status = manager.enable_module("dep_a")
        assert status["running"] is True
        assert manager.status("dep_b")["running"] is True
        assert manager.status("dep_c")["running"] is True
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        for key in ("modules.dep_a", "modules.dep_b", "modules.dep_c", "modules"):
            sys.modules.pop(key, None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg


def test_required_dependency_missing_raises(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text('{"interval_seconds":0.01,"max_batch_size":10}\n', encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))
    manager = ModuleManager(
        registry=registry,
        config_dir=config_dir,
        state_dir=state_dir,
        module_dependencies={"archiver": {"requires": ["missing_mod"]}},
    )
    with pytest.raises(ModuleLoadError):
        manager.enable_module("archiver")


def test_validate_config_detects_dependency_cycles(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "oa.json").write_text(
        """
{
  "enabled_modules": ["dep_a"],
  "modules": {
    "dependencies": {
      "dep_a": {"requires": ["dep_b"]},
      "dep_b": {"requires": ["dep_a"]}
    }
  }
}
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (config_dir / "dep_a.json").write_text("{}\n", encoding="utf-8")
    (config_dir / "dep_b.json").write_text("{}\n", encoding="utf-8")

    report = validate_all(config_dir, strict=False, registry=ModuleRegistry())
    assert report.ok is False
    assert any("dependency cycle detected" in err for err in report.main.errors)
