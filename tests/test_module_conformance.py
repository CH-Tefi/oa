from __future__ import annotations

import importlib
import inspect
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_base import BaseModule
from oa_core.module_contract import MODULE_CONTRACT_VERSION, check_module_conformance
from oa_core.module_discovery_local import discover_local_modules


def _instantiate_module_candidate(module_id: str) -> Any:
    module_obj = importlib.import_module(f"modules.{module_id}")
    if hasattr(module_obj, "create_module") and callable(getattr(module_obj, "create_module")):
        factory = getattr(module_obj, "create_module")
        try:
            return factory(module_id=module_id, runtime=None, config={})
        except TypeError:
            try:
                return factory(runtime=None, config={})
            except TypeError:
                return factory()
    for _, cls in inspect.getmembers(module_obj, inspect.isclass):
        if cls is BaseModule:
            continue
        if not issubclass(cls, BaseModule):
            continue
        if cls.__module__ != module_obj.__name__:
            continue
        return cls()
    raise AssertionError(f"no BaseModule subclass or create_module factory in modules.{module_id}")


def test_module_conformance_contract() -> None:
    module_ids = discover_local_modules("modules")
    assert module_ids, "no local modules discovered"

    failures: list[str] = []
    for module_id in module_ids:
        try:
            candidate = _instantiate_module_candidate(module_id)
            result = check_module_conformance(candidate)
            if not result.ok:
                failures.append(
                    f"{module_id}: errors={result.errors} warnings={result.warnings} contract={MODULE_CONTRACT_VERSION}"
                )
        except Exception as exc:
            failures.append(f"{module_id}: exception={exc}")

    assert not failures, "\n".join(failures)
