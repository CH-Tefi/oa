from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_manager import ModuleManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_dependency_merge_union(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "modules"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "merge_mod.py").write_text(
        """
from oa_core.module_base import BaseModule

class MergeModule(BaseModule):
    module_id = "merge_mod"
    version = "1.0.0"
    version_date = "2026-02-08"
    requires_modules = ["mod_a"]
    optional_modules = ["mod_opt_a"]

    def load_config(self, cfg):
        return dict(cfg)
""".strip()
        + "\n",
        encoding="utf-8",
    )

    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "merge_mod.json").write_text("{}\n", encoding="utf-8")

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(module_id="merge_mod", class_name="MergeModule", config_file="merge_mod.json")
    )

    sys.path.insert(0, str(tmp_path))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.merge_mod", None)
    try:
        manager = ModuleManager(
            registry=registry,
            config_dir=config_dir,
            state_dir=state_dir,
            module_dependencies={
                "merge_mod": {
                    "requires": ["mod_b"],
                    "optional": ["mod_opt_b"],
                }
            },
        )
        module = manager.load_module("merge_mod")
        deps = manager._dependency_info("merge_mod", module=module)
        assert set(deps["requires_modules"]) == {"mod_a", "mod_b"}
        assert set(deps["optional_modules"]) == {"mod_opt_a", "mod_opt_b"}
        manager.stop_all()
    finally:
        sys.path = [entry for entry in sys.path if entry != str(tmp_path)]
        sys.modules.pop("modules.merge_mod", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
