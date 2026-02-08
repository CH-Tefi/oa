"""Config validation for global and module configs."""

from __future__ import annotations

import importlib
import importlib.util
import json
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .module_base import BaseModule
from .plugin_discovery import PluginSpec, discover_plugins
from .registry import ModuleRegistry, build_default_registry

LOG = logging.getLogger("oa.config")
_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


@dataclass
class ValidationResult:
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    normalized: dict[str, Any] | None = None


@dataclass
class ValidationReport:
    ok: bool = True
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    main: ValidationResult = field(default_factory=ValidationResult)
    modules: dict[str, ValidationResult] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "main": {
                "ok": self.main.ok,
                "errors": list(self.main.errors),
                "warnings": list(self.main.warnings),
                "normalized": self.main.normalized,
            },
            "modules": {
                module_id: {
                    "ok": result.ok,
                    "errors": list(result.errors),
                    "warnings": list(result.warnings),
                    "normalized": result.normalized,
                }
                for module_id, result in self.modules.items()
            },
        }


def _load_json_file(path: Path) -> tuple[dict[str, Any] | None, list[str]]:
    errors: list[str] = []
    if not path.exists():
        return None, [f"missing file: {path}"]
    try:
        with path.open("r", encoding="utf-8") as file_obj:
            payload = json.load(file_obj)
    except json.JSONDecodeError as exc:
        return None, [f"invalid JSON syntax in {path}: {exc}"]
    except OSError as exc:
        return None, [f"cannot read {path}: {exc}"]

    if not isinstance(payload, dict):
        return None, [f"config must be a JSON object in {path}"]
    return payload, errors


def load_main_config(config_dir: Path) -> tuple[dict[str, Any] | None, Path, list[str]]:
    primary = config_dir / "oa.json"
    payload, errors = _load_json_file(primary)
    if payload is not None:
        return payload, primary, []
    return None, primary, errors


def validate_main_config(path: Path, *, strict: bool = False) -> ValidationResult:
    result = ValidationResult(ok=True)
    payload, errors = _load_json_file(path)
    if payload is None:
        result.ok = False
        result.errors.extend(errors)
        return result

    warnings: list[str] = []
    allowed_keys = {
        "enabled_modules",
        "logging",
        "registry",
        "event_bus",
        "services",
        "diagnostics",
        "control_socket",
        "startup",
        "logbook",
        "modules",
        "store",
    }
    unknown_keys = sorted([key for key in payload.keys() if key not in allowed_keys])
    if unknown_keys:
        warnings.append(f"unknown keys in {path.name}: {unknown_keys}")
    for legacy_key, new_key in [
        ("socket_path", "control_socket.path"),
        ("socket_mode", "control_socket.mode"),
        ("socket_group", "control_socket.group"),
    ]:
        if legacy_key in payload:
            warnings.append(f"deprecated key {legacy_key} detected, use {new_key}")

    enabled_modules = payload.get("enabled_modules", [])
    if not isinstance(enabled_modules, list) or not all(isinstance(item, str) for item in enabled_modules):
        result.errors.append("enabled_modules must be list[str]")

    optional_dict_keys = [
        "logging",
        "registry",
        "event_bus",
        "services",
        "diagnostics",
        "control_socket",
        "startup",
        "logbook",
        "modules",
        "store",
    ]
    for key in optional_dict_keys:
        value = payload.get(key)
        if value is not None and not isinstance(value, dict):
            result.errors.append(f"{key} must be object")

    del strict
    modules_cfg = payload.get("modules")
    if isinstance(modules_cfg, dict):
        sources = modules_cfg.get("sources", {})
        if sources is not None and not isinstance(sources, dict):
            result.errors.append("modules.sources must be object if set")
        elif isinstance(sources, dict):
            for module_id, source in sources.items():
                if not isinstance(module_id, str):
                    result.errors.append("modules.sources keys must be strings")
                    continue
                if str(source).strip().lower() not in {"auto", "local", "plugin"}:
                    result.errors.append(
                        f"invalid modules.sources value for {module_id}: {source} (expected auto|local|plugin)"
                    )
        dependencies = modules_cfg.get("dependencies")
        if dependencies is not None and not isinstance(dependencies, dict):
            result.errors.append("modules.dependencies must be object if set")
        elif isinstance(dependencies, dict):
            for module_id, dep_cfg in dependencies.items():
                if not isinstance(module_id, str) or module_id.strip() == "":
                    result.errors.append("modules.dependencies keys must be non-empty strings")
                    continue
                if isinstance(dep_cfg, list):
                    if not all(isinstance(item, str) for item in dep_cfg):
                        result.errors.append(f"modules.dependencies[{module_id}] list entries must be strings")
                elif isinstance(dep_cfg, dict):
                    for key in ("requires", "optional"):
                        values = dep_cfg.get(key, [])
                        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
                            result.errors.append(
                                f"modules.dependencies[{module_id}].{key} must be list[str]"
                            )
                else:
                    result.errors.append(
                        f"modules.dependencies[{module_id}] must be list[str] or object with requires/optional"
                    )
        local_enabled = modules_cfg.get("local_enabled")
        if local_enabled is not None and not isinstance(local_enabled, bool):
            result.errors.append("modules.local_enabled must be bool")
        local_package = modules_cfg.get("local_package")
        if local_package is not None and (not isinstance(local_package, str) or local_package.strip() == ""):
            result.errors.append("modules.local_package must be non-empty str")
    store_cfg = payload.get("store")
    if isinstance(store_cfg, dict):
        repo_url = store_cfg.get("repo_url")
        if repo_url is None or str(repo_url).strip() == "":
            result.errors.append("store.repo_url must be set when store is configured")
        branch = store_cfg.get("branch", "main")
        if not isinstance(branch, str) or branch.strip() == "":
            result.errors.append("store.branch must be non-empty str")
        ttl_value = store_cfg.get("refresh_ttl_s", 300)
        if not isinstance(ttl_value, (int, float)) or float(ttl_value) < 0:
            result.errors.append("store.refresh_ttl_s must be number >= 0")
        install_mode = str(store_cfg.get("install_mode", "wheel")).strip().lower()
        if install_mode not in {"wheel", "pip-git"}:
            result.errors.append("store.install_mode must be 'wheel' or 'pip-git'")
        trust_mode = str(store_cfg.get("trust", "pinned")).strip().lower()
        if trust_mode not in {"pinned", "head"}:
            result.errors.append("store.trust must be 'pinned' or 'head'")
        allow_restart = store_cfg.get("allow_systemd_restart", False)
        if not isinstance(allow_restart, bool):
            result.errors.append("store.allow_systemd_restart must be bool")
    result.warnings.extend(warnings)

    result.ok = not result.errors
    result.normalized = payload
    return result


def _normalize_dependencies(raw: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
    out: dict[str, dict[str, list[str]]] = {}
    for module_id, dep_cfg in raw.items():
        if not isinstance(module_id, str):
            continue
        key = module_id.strip()
        if key == "":
            continue
        requires: list[str] = []
        optional: list[str] = []
        if isinstance(dep_cfg, list):
            requires = [item.strip() for item in dep_cfg if isinstance(item, str) and item.strip() != ""]
        elif isinstance(dep_cfg, dict):
            req_values = dep_cfg.get("requires", [])
            opt_values = dep_cfg.get("optional", [])
            requires = [item.strip() for item in req_values if isinstance(item, str) and item.strip() != ""]
            optional = [item.strip() for item in opt_values if isinstance(item, str) and item.strip() != ""]
        requires = [item for item in requires if item != key]
        optional = [item for item in optional if item != key and item not in requires]
        out[key] = {
            "requires": sorted(set(requires)),
            "optional": sorted(set(optional)),
        }
    return out


def _dependency_cycle_errors(dependencies: dict[str, dict[str, list[str]]]) -> list[str]:
    errors: list[str] = []
    state: dict[str, str] = {}

    def visit(module_id: str, stack: list[str]) -> None:
        current = state.get(module_id)
        if current == "done":
            return
        if current == "visiting":
            cycle = " -> ".join(stack + [module_id])
            errors.append(f"dependency cycle detected: {cycle}")
            return
        state[module_id] = "visiting"
        for required_id in dependencies.get(module_id, {}).get("requires", []):
            if required_id in dependencies:
                visit(required_id, stack + [module_id])
        state[module_id] = "done"

    for module_id in dependencies:
        visit(module_id, [])
    return errors


def _expand_required_modules(seed: list[str], dependencies: dict[str, dict[str, list[str]]]) -> list[str]:
    queue: deque[str] = deque(seed)
    seen: set[str] = set(seed)
    while queue:
        module_id = queue.popleft()
        for required_id in dependencies.get(module_id, {}).get("requires", []):
            if required_id in seen:
                continue
            seen.add(required_id)
            queue.append(required_id)
    return sorted(seen)


def validate_module_config(
    module_id: str,
    cfg_path: Path,
    registry: ModuleRegistry,
    *,
    source: str = "auto",
    plugin_specs: dict[str, PluginSpec] | None = None,
    group: str = "oa.modules",
    strict: bool = False,
) -> ValidationResult:
    del strict
    result = ValidationResult(ok=True)
    plugin_specs = dict(plugin_specs or {})

    payload, errors = _load_json_file(cfg_path)
    if payload is None:
        result.ok = False
        result.errors.extend(errors)
        return result

    selected = str(source).strip().lower() if source else "auto"
    if selected not in {"auto", "local", "plugin"}:
        result.ok = False
        result.errors.append(f"invalid source for {module_id}: {source}")
        return result

    local_exists = importlib.util.find_spec(f"modules.{module_id}") is not None
    has_plugin = module_id in plugin_specs
    effective_source = selected
    if selected == "auto":
        if local_exists:
            effective_source = "local"
        elif has_plugin:
            effective_source = "plugin"
        else:
            result.ok = False
            result.errors.append(f"module import failed for {module_id}: no local or plugin source available")
            return result
    elif selected == "local" and not local_exists:
        result.ok = False
        result.errors.append(f"module import failed for {module_id}: local module missing")
        return result
    elif selected == "plugin" and not has_plugin:
        result.ok = False
        result.errors.append(f"module import failed for {module_id}: plugin entry point missing in {group}")
        return result

    try:
        if effective_source == "local":
            module_obj = importlib.import_module(f"modules.{module_id}")
            class_name = None
            try:
                class_name = registry.get(module_id).class_name
            except Exception:
                class_name = None
            if class_name and hasattr(module_obj, class_name):
                module_cls = getattr(module_obj, class_name)
            else:
                module_cls = None
                for value in module_obj.__dict__.values():
                    if isinstance(value, type) and issubclass(value, BaseModule) and value is not BaseModule:
                        if value.__module__ == module_obj.__name__:
                            module_cls = value
                            break
                if module_cls is None:
                    raise TypeError("no BaseModule subclass found")
            module = module_cls()
        else:
            plugin_spec = plugin_specs[module_id]
            if not plugin_spec.compatibility.ok:
                result.ok = False
                result.errors.append(
                    f"plugin incompatible for {module_id}: {plugin_spec.compatibility.reason}"
                )
                return result
            target = plugin_spec.load()
            if isinstance(target, type):
                try:
                    module = target(module_id=module_id, runtime=None, config=payload)
                except TypeError:
                    try:
                        module = target(runtime=None, config=payload)
                    except TypeError:
                        module = target()
            else:
                try:
                    module = target(module_id=module_id, runtime=None, config=payload)
                except TypeError:
                    try:
                        module = target(runtime=None, config=payload)
                    except TypeError:
                        module = target()
        if not isinstance(module, BaseModule):
            raise TypeError("module does not inherit BaseModule")
        normalized = module.load_config(payload)
        if not isinstance(normalized, dict):
            raise TypeError("load_config must return dict")
        result.normalized = normalized
    except Exception as exc:
        result.ok = False
        result.errors.append(f"load_config failed for {module_id}: {exc}")
        return result

    log_level = payload.get("log_level")
    if isinstance(log_level, str) and log_level.upper() not in _VALID_LOG_LEVELS:
        result.warnings.append(
            f"unknown log_level in {cfg_path.name}: {log_level}; valid={sorted(_VALID_LOG_LEVELS)}"
        )

    result.ok = not result.errors
    return result


def validate_all(
    config_dir: Path,
    *,
    only_modules: list[str] | None = None,
    strict: bool = False,
    registry: ModuleRegistry | None = None,
    plugin_group: str = "oa.modules",
) -> ValidationReport:
    report = ValidationReport(ok=True)
    reg = registry or build_default_registry()

    main_payload, main_path, main_warnings = load_main_config(config_dir)
    main_result = ValidationResult(ok=True)
    if main_payload is None:
        main_result.ok = False
        main_result.errors.extend(main_warnings)
    else:
        main_result = validate_main_config(main_path, strict=strict)
        main_result.warnings.extend(main_warnings)

    report.main = main_result
    report.errors.extend(main_result.errors)
    report.warnings.extend(main_result.warnings)

    enabled_modules: list[str] = []
    module_sources: dict[str, str] = {}
    dependency_cfg: dict[str, dict[str, list[str]]] = {}
    if main_result.normalized is not None:
        enabled_modules = list(main_result.normalized.get("enabled_modules", []))
        modules_cfg = dict(main_result.normalized.get("modules") or {})
        module_sources = {
            str(module_id): str(source)
            for module_id, source in dict(modules_cfg.get("sources") or {}).items()
        }
        dependency_cfg = _normalize_dependencies(dict(modules_cfg.get("dependencies") or {}))
        dep_errors = _dependency_cycle_errors(dependency_cfg)
        if dep_errors:
            main_result.ok = False
            main_result.errors.extend(dep_errors)
            report.errors.extend(dep_errors)

    plugin_specs = discover_plugins(group=plugin_group)

    base_ids = list(only_modules or enabled_modules or reg.list_ids())
    module_ids = _expand_required_modules(base_ids, dependency_cfg)
    for module_id in module_ids:
        if module_id in reg.list_ids():
            definition = reg.get(module_id)
            cfg_path = config_dir / definition.config_file
        else:
            cfg_path = config_dir / f"{module_id}.json"
        if not cfg_path.exists():
            warning_result = ValidationResult(ok=True, warnings=[f"missing config file: {cfg_path}"])
            report.modules[module_id] = warning_result
            report.warnings.extend(warning_result.warnings)
            continue

        try:
            module_result = validate_module_config(
                module_id,
                cfg_path,
                reg,
                source=module_sources.get(module_id, "auto"),
                plugin_specs=plugin_specs,
                group=plugin_group,
                strict=strict,
            )
        except Exception as exc:
            module_result = ValidationResult(ok=False, errors=[f"validation failed for {module_id}: {exc}"])

        report.modules[module_id] = module_result
        report.errors.extend(module_result.errors)
        report.warnings.extend(module_result.warnings)

    report.ok = len(report.errors) == 0
    return report


def render_report(report: ValidationReport, *, print_normalized: bool = False) -> str:
    lines: list[str] = []

    main_state = "OK" if report.main.ok else "ERROR"
    lines.append(f"oa.json: {main_state}")
    for err in report.main.errors:
        lines.append(f"  error: {err}")
    for warning in report.main.warnings:
        lines.append(f"  warning: {warning}")
    if print_normalized and report.main.normalized is not None:
        lines.append(f"  normalized: {json.dumps(report.main.normalized, sort_keys=True)}")

    for module_id in sorted(report.modules.keys()):
        result = report.modules[module_id]
        state = "OK" if result.ok else "ERROR"
        lines.append(f"module {module_id}: {state}")
        for err in result.errors:
            lines.append(f"  error: {err}")
        for warning in result.warnings:
            lines.append(f"  warning: {warning}")
        if print_normalized and result.normalized is not None:
            lines.append(f"  normalized: {json.dumps(result.normalized, sort_keys=True)}")

    lines.append(f"summary: errors={len(report.errors)} warnings={len(report.warnings)}")
    return "\n".join(lines)


def report_exit_code(report: ValidationReport, *, strict: bool = False) -> int:
    if report.errors:
        return 2
    if strict and report.warnings:
        return 1
    return 0
