"""Formal OA module contract checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MODULE_CONTRACT_VERSION = 1


@dataclass
class ConformanceResult:
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _is_list_of_str(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def check_module_conformance(module_obj: Any) -> ConformanceResult:
    result = ConformanceResult(ok=True)

    module_id = getattr(module_obj, "module_id", None)
    version = getattr(module_obj, "version", None)
    version_date = getattr(module_obj, "version_date", None)
    requires_services = getattr(module_obj, "requires_services", None)
    optional_services = getattr(module_obj, "optional_services", None)
    requires_modules = getattr(module_obj, "requires_modules", None)
    optional_modules = getattr(module_obj, "optional_modules", None)
    dependency_policy = getattr(module_obj, "dependency_policy", None)
    dependency_wait_timeout_s = getattr(module_obj, "dependency_wait_timeout_s", None)

    if not isinstance(module_id, str) or module_id.strip() == "":
        result.errors.append("module_id must be non-empty str")
    if not isinstance(version, str) or version.strip() == "":
        result.errors.append("version must be non-empty str")
    if not isinstance(version_date, str) or version_date.strip() == "":
        result.errors.append("version_date must be non-empty str")
    if not _is_list_of_str(requires_services):
        result.errors.append("requires_services must be list[str]")
    if not _is_list_of_str(optional_services):
        result.errors.append("optional_services must be list[str]")
    if not _is_list_of_str(requires_modules):
        result.errors.append("requires_modules must be list[str]")
    if not _is_list_of_str(optional_modules):
        result.errors.append("optional_modules must be list[str]")
    if dependency_policy not in {"strict", "degraded"}:
        result.errors.append("dependency_policy must be strict|degraded")
    if not isinstance(dependency_wait_timeout_s, (int, float)):
        result.errors.append("dependency_wait_timeout_s must be float")
    elif float(dependency_wait_timeout_s) < 0:
        result.errors.append("dependency_wait_timeout_s must be >= 0")

    for method_name in ["load_config", "reload_config", "diff_config", "status", "start", "stop", "on_unload"]:
        method = getattr(module_obj, method_name, None)
        if method is None or not callable(method):
            result.errors.append(f"{method_name} must exist and be callable")

    try:
        status = module_obj.status()
        if not isinstance(status, dict):
            result.errors.append("status() must return dict")
        else:
            for key in ["module_id", "enabled", "running", "version", "version_date", "health"]:
                if key not in status:
                    result.errors.append(f"status() missing key: {key}")
    except Exception as exc:
        result.errors.append(f"status() failed: {exc}")

    try:
        diff = module_obj.diff_config({}, {})
        if not isinstance(diff, dict):
            result.errors.append("diff_config() must return dict")
        else:
            if not isinstance(diff.get("changed_keys"), list):
                result.errors.append("diff_config.changed_keys must be list")
            if not isinstance(diff.get("requires_restart"), bool):
                result.errors.append("diff_config.requires_restart must be bool")
            if not isinstance(diff.get("reason"), str):
                result.errors.append("diff_config.reason must be str")
    except Exception as exc:
        result.errors.append(f"diff_config() failed: {exc}")

    try:
        normalized = module_obj.load_config({})
        if not isinstance(normalized, dict):
            result.errors.append("load_config({}) must return dict")
    except Exception as exc:
        result.warnings.append(f"load_config({{}}) failed: {exc}")

    result.ok = len(result.errors) == 0
    return result
