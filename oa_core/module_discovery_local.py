"""Local module discovery for repository modules package."""

from __future__ import annotations

from pathlib import Path


def discover_local_modules(modules_pkg: str = "modules_local") -> list[str]:
    pkg_path = Path(modules_pkg)
    if not pkg_path.exists() or not pkg_path.is_dir():
        return []
    module_ids: list[str] = []
    for item in sorted(pkg_path.glob("*.py")):
        if item.name == "__init__.py":
            continue
        module_ids.append(item.stem)
    return module_ids
