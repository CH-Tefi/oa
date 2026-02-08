#!/usr/bin/env python3
"""Generate a new OA module scaffold from golden templates."""

from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

MODULE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _class_name_from_module_id(module_id: str) -> str:
    parts = [part for part in module_id.split("_") if part]
    return "".join(part.capitalize() for part in parts) + "Module"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def create_module_scaffold(
    *,
    root: Path,
    template_root: Path,
    module_id: str,
    with_config: bool = True,
    with_doc: bool = True,
) -> list[Path]:
    if not MODULE_ID_RE.match(module_id):
        raise ValueError("module_id must match ^[a-z][a-z0-9_]*$")

    module_class = _class_name_from_module_id(module_id)
    version_date = date.today().isoformat()

    module_template_path = template_root / "module_template.py"
    config_template_path = template_root / "module_config_template.json"
    if not module_template_path.exists():
        raise FileNotFoundError(f"missing template: {module_template_path}")
    if with_config and not config_template_path.exists():
        raise FileNotFoundError(f"missing template: {config_template_path}")

    module_target = root / "modules" / f"{module_id}.py"
    config_target = root / "config" / f"{module_id}.json"
    doc_target = root / "docs" / "modules" / f"{module_id}.md"
    init_target = root / "modules" / "__init__.py"

    to_create = [module_target]
    if with_config:
        to_create.append(config_target)
    if with_doc:
        to_create.append(doc_target)
    for path in to_create:
        if path.exists():
            raise FileExistsError(f"target exists: {path}")

    module_text = _read_text(module_template_path)
    module_text = module_text.replace("__MODULE_ID__", module_id)
    module_text = module_text.replace("__MODULE_CLASS__", module_class)
    module_text = module_text.replace("__VERSION_DATE__", version_date)
    _write_text(module_target, module_text)

    if not init_target.exists():
        _write_text(init_target, "\n")

    created = [module_target]
    if with_config:
        config_text = _read_text(config_template_path)
        _write_text(config_target, config_text)
        created.append(config_target)

    if with_doc:
        doc_text = f"""# {module_id}

## Purpose

Describe what this module does.

## Config

- `enabled`: start enabled in runtime
- `log_level`: module logger level
- `loop_interval_s`: loop interval in seconds
- `dependency_policy`: strict|degraded
- `dependency_wait_timeout_s`: dependency wait timeout in seconds

## Events

- `{module_id}.tick`
- `{module_id}.service_called`

## Services

- `{module_id}.do_thing(payload=None)`
"""
        _write_text(doc_target, doc_text)
        created.append(doc_target)

    return created


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Create a new OA module scaffold")
    parser.add_argument("--id", dest="module_id", required=True, help="module id, example: my_module")
    parser.add_argument("--root", dest="root", default=None, help="target OA repo root")
    parser.add_argument(
        "--template-root",
        dest="template_root",
        default=None,
        help="template directory, default: <repo>/templates",
    )
    parser.add_argument("--with-config", dest="with_config", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--with-doc", dest="with_doc", action=argparse.BooleanOptionalAction, default=True)
    return parser


def main() -> int:
    parser = _build_parser()
    args = parser.parse_args()

    script_path = Path(__file__).resolve()
    default_root = script_path.parents[1]
    root = Path(args.root).resolve() if args.root else default_root
    template_root = Path(args.template_root).resolve() if args.template_root else root / "templates"

    try:
        created = create_module_scaffold(
            root=root,
            template_root=template_root,
            module_id=str(args.module_id).strip(),
            with_config=bool(args.with_config),
            with_doc=bool(args.with_doc),
        )
    except Exception as exc:
        print(f"error: {exc}")
        return 1

    for path in created:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
