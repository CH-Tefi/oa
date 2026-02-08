from __future__ import annotations

import importlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.oa_new_module import create_module_scaffold


def test_module_generator_creates_files_and_module_loads(tmp_path: Path) -> None:
    root = tmp_path / "oa_repo"
    (root / "modules").mkdir(parents=True)
    (root / "config").mkdir(parents=True)
    (root / "docs").mkdir(parents=True)

    template_root = Path(__file__).resolve().parents[1] / "templates"
    created = create_module_scaffold(
        root=root,
        template_root=template_root,
        module_id="golden_mod",
        with_config=True,
        with_doc=True,
    )
    created_set = {path.relative_to(root).as_posix() for path in created}
    assert "modules/golden_mod.py" in created_set
    assert "config/golden_mod.json" in created_set
    assert "docs/modules/golden_mod.md" in created_set

    sys.path.insert(0, str(root))
    old_modules_pkg = sys.modules.pop("modules", None)
    sys.modules.pop("modules.golden_mod", None)
    try:
        mod = importlib.import_module("modules.golden_mod")
        cls = getattr(mod, "GoldenModModule")
        instance = cls()
        normalized = instance.load_config({})
        assert isinstance(normalized, dict)
        assert normalized["loop_interval_s"] == 1.0
        assert normalized["dependency_policy"] == "strict"
    finally:
        sys.path = [entry for entry in sys.path if entry != str(root)]
        sys.modules.pop("modules.golden_mod", None)
        sys.modules.pop("modules", None)
        if old_modules_pkg is not None:
            sys.modules["modules"] = old_modules_pkg
