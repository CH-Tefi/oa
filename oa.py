"""Order Assistant entry point."""

from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
import time
import importlib
import inspect
from pathlib import Path
from typing import Any

from oa_core.control_socket import (
    ControlSocketServer,
    parse_socket_mode,
    resolve_control_socket_path,
    send_command,
)
from oa_core.config_validator import (
    report_exit_code,
    render_report,
    validate_all,
)
from oa_core.deprecations import warn_deprecated
from oa_core.module_base import BaseModule
from oa_core.module_contract import check_module_conformance
from oa_core.module_discovery_local import discover_local_modules
from oa_core.logbook import LogbookReader
from oa_core.logging_setup import setup_logging
from oa_core.module_manager import CommunicationManager
from oa_core.registry import build_default_registry
from oa_core.runtime import OARuntime
from oa_core.state_tools import (
    StateValidationResult,
    fix_state_dict,
    mask_secrets,
    read_state,
    strict_state_checks,
    validate_state_dict,
    write_state_atomic,
)
from oa_core.utils import read_json
from oa_core.versioning import MODULE_API_VERSION, OA_VERSION

LOG = logging.getLogger("oa")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oa", description="Order Assistant (OA)")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run")
    run_parser.add_argument("--socket", dest="socket_path", default=None)

    ctl_parser = sub.add_parser("ctl")
    ctl_parser.add_argument("--socket", dest="socket_path", default=None)
    ctl_parser.add_argument(
        "ctl_command",
        choices=[
            "list",
            "status",
            "diagnostics",
            "logbook",
            "store",
            "installed",
            "enable",
            "disable",
            "reload-config",
            "upgrade",
            "hot-reload",
        ],
    )
    ctl_parser.add_argument("ctl_arg1", nargs="?")
    ctl_parser.add_argument("ctl_arg2", nargs="?")
    ctl_parser.add_argument("--ref", dest="store_ref", default=None)
    ctl_parser.add_argument("--core", dest="show_core", action="store_true")
    ctl_parser.add_argument("--no-enable", dest="no_enable", action="store_true")

    diagnostics_parser = sub.add_parser("diagnostics")
    diagnostics_parser.add_argument("--socket", dest="socket_path", default=None)
    diagnostics_parser.add_argument("--module", dest="module_id", default=None)
    diagnostics_parser.add_argument("--json", dest="json_output", action="store_true")
    diagnostics_parser.add_argument("--watch", dest="watch_seconds", type=float, default=0.0)
    diagnostics_parser.add_argument("--degraded-only", action="store_true")

    logbook_parser = sub.add_parser("logbook")
    logbook_parser.add_argument("--socket", dest="socket_path", default=None)
    logbook_parser.add_argument("--tail", dest="tail", type=int, default=100)
    logbook_parser.add_argument("--since-minutes", dest="since_minutes", type=float, default=None)
    logbook_parser.add_argument("--module", dest="module_id", default=None)
    logbook_parser.add_argument("--event", dest="event", default=None)
    logbook_parser.add_argument("--json", dest="json_output", action="store_true")

    validate_parser = sub.add_parser("validate-config")
    validate_parser.add_argument("--module", dest="module_ids", action="append", default=None)
    validate_parser.add_argument("--strict", action="store_true")
    validate_parser.add_argument("--print-normalized", action="store_true")
    validate_parser.add_argument("--json", dest="json_output", action="store_true")

    validate_modules_parser = sub.add_parser("validate-modules")
    validate_modules_parser.add_argument("--json", dest="json_output", action="store_true")

    sub.add_parser("info")
    sub.add_parser("version")

    state_parser = sub.add_parser("state")
    state_sub = state_parser.add_subparsers(dest="state_action", required=True)

    state_dump = state_sub.add_parser("dump")
    state_dump.add_argument("module_id")
    state_dump.add_argument("--raw", action="store_true")
    state_dump.add_argument("--module-only", action="store_true")
    state_dump.add_argument("--meta-only", action="store_true")
    state_dump.add_argument("--path", dest="path", default=None)

    state_validate = state_sub.add_parser("validate")
    state_validate.add_argument("module_id")
    state_validate.add_argument("--strict", action="store_true")
    state_validate.add_argument("--json", dest="json_output", action="store_true")
    state_validate.add_argument("--fix", action="store_true")
    state_validate.add_argument("--path", dest="path", default=None)

    # Legacy direct mode for backward compatibility.
    sub.add_parser("list")
    status_parser = sub.add_parser("status")
    status_parser.add_argument("module_id", nargs="?")
    enable_parser = sub.add_parser("enable")
    enable_parser.add_argument("module_id")
    disable_parser = sub.add_parser("disable")
    disable_parser.add_argument("module_id")
    reload_parser = sub.add_parser("reload-config")
    reload_parser.add_argument("module_id")
    upgrade_parser = sub.add_parser("upgrade")
    upgrade_parser.add_argument("module_id")
    hot_reload_parser = sub.add_parser("hot-reload")
    hot_reload_parser.add_argument("module_id")
    return parser


def run_command(manager: CommunicationManager, args: argparse.Namespace) -> dict[str, Any]:
    if args.command == "list":
        return manager.execute("list")
    if args.command == "status":
        return manager.execute("status", getattr(args, "module_id", None))
    if args.command == "enable":
        return manager.execute("enable", args.module_id)
    if args.command == "disable":
        return manager.execute("disable", args.module_id)
    if args.command == "reload-config":
        report = validate_all(
            manager.store.config_dir,
            only_modules=[args.module_id],
            strict=False,
            registry=manager.registry,
        )
        if report.errors:
            raise ValueError(render_report(report, print_normalized=False))
        return manager.execute("reload-config", args.module_id)
    if args.command == "upgrade":
        return manager.execute("upgrade", args.module_id)
    if args.command == "hot-reload":
        return manager.execute("hot-reload", args.module_id)
    raise ValueError(f"unsupported command: {args.command}")


def _apply_config_deprecations(
    cfg: dict[str, Any],
    *,
    emit_event: Any | None = None,
) -> dict[str, Any]:
    updated = dict(cfg)
    control_socket = dict(updated.get("control_socket") or {})
    if "socket_path" in updated and "path" not in control_socket:
        control_socket["path"] = str(updated["socket_path"])
        warn_deprecated(
            "config.socket_path",
            "top-level key 'socket_path' is deprecated; use control_socket.path",
            once_key="config:key:socket_path",
            emit_event=emit_event,
        )
    if "socket_mode" in updated and "mode" not in control_socket:
        control_socket["mode"] = str(updated["socket_mode"])
        warn_deprecated(
            "config.socket_mode",
            "top-level key 'socket_mode' is deprecated; use control_socket.mode",
            once_key="config:key:socket_mode",
            emit_event=emit_event,
        )
    if "socket_group" in updated and "group" not in control_socket:
        control_socket["group"] = str(updated["socket_group"])
        warn_deprecated(
            "config.socket_group",
            "top-level key 'socket_group' is deprecated; use control_socket.group",
            once_key="config:key:socket_group",
            emit_event=emit_event,
        )
    if control_socket:
        updated["control_socket"] = control_socket
    return updated


def _load_main_config(root: Path, *, emit_deprecation_warning: bool = True) -> tuple[dict[str, Any], Path]:
    del emit_deprecation_warning
    primary = root / "config" / "oa.json"
    return read_json(primary, {}), primary


def create_manager(root: Path) -> tuple[dict[str, Any], CommunicationManager]:
    oa_config, config_path = _load_main_config(root, emit_deprecation_warning=False)
    oa_config["_root_path"] = str(root)
    setup_logging(oa_config)
    runtime = OARuntime(oa_config)
    emit = lambda payload: runtime.event_bus.publish("runtime.deprecated", payload, source="core")
    oa_config = _apply_config_deprecations(oa_config, emit_event=emit)
    modules_cfg = dict(oa_config.get("modules") or {})
    module_sources = {
        str(module_id): str(source)
        for module_id, source in dict(modules_cfg.get("sources") or {}).items()
    }
    module_dependencies = dict(modules_cfg.get("dependencies") or {})
    manager = CommunicationManager(
        registry=build_default_registry(),
        config_dir=root / "config",
        state_dir=root / "state",
        runtime=runtime,
        registry_cfg=dict(oa_config.get("registry") or {}),
        store_cfg={
            "repo_url": dict(oa_config.get("store") or {}).get("repo_url"),
            "branch": dict(oa_config.get("store") or {}).get("branch", "main"),
            "cache_dir": dict(oa_config.get("store") or {}).get("cache_dir"),
            "refresh_ttl_s": dict(oa_config.get("store") or {}).get("refresh_ttl_s", 300),
            "install_mode": dict(oa_config.get("store") or {}).get("install_mode", "wheel"),
            "trust": dict(oa_config.get("store") or {}).get("trust", "pinned"),
            "allow_systemd_restart": dict(oa_config.get("store") or {}).get("allow_systemd_restart", False),
        },
        local_modules_cfg={
            "enabled": bool(dict(modules_cfg).get("local_enabled", False)),
            "package": str(dict(modules_cfg).get("local_package", "modules_local")),
        },
        module_sources=module_sources,
        module_dependencies=module_dependencies,
    )
    return oa_config, manager


def run_daemon(root: Path, args: argparse.Namespace) -> int:
    oa_config, manager = create_manager(root)
    startup_cfg = dict(oa_config.get("startup") or {})
    if bool(startup_cfg.get("validate_config", False)):
        preflight = validate_all(
            root / "config",
            only_modules=list(oa_config.get("enabled_modules", [])),
            strict=False,
            registry=manager.registry,
        )
        if preflight.errors:
            LOG.error("startup config validation failed")
            LOG.error("\n%s", render_report(preflight))
            manager.runtime.close()
            return 2

    registry_cfg = dict(oa_config.get("registry") or {})
    restore_on_start = bool(registry_cfg.get("restore_on_start", False))
    enabled_modules = list(oa_config.get("enabled_modules", []))
    if restore_on_start:
        restored = manager.restore_enabled_modules()
        if restored:
            LOG.info("restored enabled modules from registry: %s", restored)
        else:
            manager.start_enabled(enabled_modules)
    else:
        manager.start_enabled(enabled_modules)

    control_cfg = dict(oa_config.get("control_socket") or {})
    configured_path = args.socket_path if args.socket_path else control_cfg.get("path")
    socket_path = resolve_control_socket_path(root, configured_path)
    socket_mode = parse_socket_mode(control_cfg.get("mode"), default=0o660)
    socket_group = control_cfg.get("group")
    if socket_group is not None and str(socket_group).strip() == "":
        socket_group = None

    stop_event = threading.Event()
    server = ControlSocketServer(
        manager=manager,
        socket_path=socket_path,
        stop_event=stop_event,
        socket_mode=socket_mode,
        socket_group=str(socket_group) if socket_group else None,
    )
    server.start()
    LOG.info("oa daemon started with control socket: %s", socket_path)

    def handle_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    try:
        while not stop_event.is_set():
            time.sleep(0.5)
        return 0
    finally:
        server.stop()
        manager.stop_all()
        manager.runtime.close()
        LOG.info("oa daemon stopped")


def run_ctl(root: Path, args: argparse.Namespace) -> int:
    oa_config, _ = _load_main_config(root)
    oa_config = _apply_config_deprecations(oa_config)
    control_cfg = dict(oa_config.get("control_socket") or {})
    configured_path = args.socket_path if args.socket_path else control_cfg.get("path")
    socket_path = resolve_control_socket_path(root, configured_path)

    payload: dict[str, Any] = {}
    module_id = args.ctl_arg1
    ctl_command = str(args.ctl_command)
    if ctl_command == "store":
        store_action = str(args.ctl_arg1 or "").strip().lower()
        store_target = args.ctl_arg2
        if store_action == "list":
            payload = {"cmd": "store_list"}
        elif store_action == "refresh":
            payload = {"cmd": "store_refresh"}
        elif store_action == "install":
            if store_target is None:
                print("module_id is required for ctl store install")
                return 2
            payload = {
                "cmd": "store_install",
                "module_id": store_target,
                "ref": args.store_ref,
                "enable": not bool(args.no_enable),
            }
        elif store_action == "remove":
            if store_target is None:
                print("module_id is required for ctl store remove")
                return 2
            payload = {"cmd": "store_remove", "module_id": store_target}
        elif store_action == "upgrade":
            payload = {"cmd": "store_upgrade", "ref": args.store_ref}
            if store_target is not None:
                payload["module_id"] = store_target
        else:
            print("unsupported ctl store action; use list|refresh|install|remove|upgrade")
            return 2
    elif ctl_command == "installed":
        payload = {"cmd": "installed_list"}
    elif ctl_command == "list":
        payload = {"cmd": "list", "include_core": bool(args.show_core)}
    elif ctl_command == "status":
        payload = {"cmd": "status"}
        if module_id is not None:
            payload["module_id"] = module_id
    elif ctl_command == "enable":
        if module_id is None:
            print("module_id is required for ctl enable")
            return 2
        payload = {"cmd": "module_enable", "module_id": module_id}
    elif ctl_command == "disable":
        if module_id is None:
            print("module_id is required for ctl disable")
            return 2
        payload = {"cmd": "module_disable", "module_id": module_id}
    elif ctl_command == "upgrade":
        payload = {"cmd": "module_upgrade"}
        if module_id is not None:
            payload["module_id"] = module_id
    else:
        payload = {"cmd": ctl_command}
        if module_id is not None:
            payload["module_id"] = module_id
    try:
        response = send_command(socket_path, payload)
    except RuntimeError as exc:
        LOG.warning("control socket unavailable, fallback to local execution: %s", exc)
        _, manager = create_manager(root)
        try:
            cmd = str(payload.get("cmd"))
            fallback_module_id = payload.get("module_id")
            options = {
                key: value for key, value in payload.items() if key not in {"cmd", "module_id"} and value is not None
            }
            result = manager.execute(cmd, fallback_module_id, **options)
            response = {"ok": True, "result": result, "fallback": "local"}
        except Exception as local_exc:
            response = {"ok": False, "error": str(local_exc), "fallback": "local"}
        finally:
            manager.stop_all()
            manager.runtime.close()

    if response.get("ok") is True:
        print(json.dumps(response, indent=2, sort_keys=True))
        return 0
    print(json.dumps(response, indent=2, sort_keys=True))
    return 1


def _format_age(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    return f"{seconds:.1f}"


def _counters_summary(counters: dict[str, Any] | None) -> str:
    if not counters:
        return "-"
    items = sorted(counters.items(), key=lambda item: item[0])[:3]
    return ",".join([f"{key}={value}" for key, value in items])


def format_diagnostics_table(modules: dict[str, Any]) -> str:
    now = time.time()
    headers = [
        "module_id",
        "enabled",
        "running",
        "health",
        "last_heartbeat_age_s",
        "last_error_age_s",
        "last_cycle_ms",
        "avg_cycle_ms",
        "counters_summary",
    ]
    rows: list[list[str]] = []
    for module_id in sorted(modules.keys()):
        payload = modules[module_id]
        diagnostics = payload.get("diagnostics") or {}
        heartbeat_ts = float(diagnostics.get("last_heartbeat_ts") or 0.0)
        error_ts = float(diagnostics.get("last_error_ts") or 0.0)
        heartbeat_age = now - heartbeat_ts if heartbeat_ts > 0 else None
        error_age = now - error_ts if error_ts > 0 else None
        rows.append(
            [
                module_id,
                str(bool(payload.get("enabled", False))).lower(),
                str(bool(payload.get("running", False))).lower(),
                str(diagnostics.get("health", "unknown")),
                _format_age(heartbeat_age),
                _format_age(error_age),
                "-" if diagnostics.get("last_cycle_ms") is None else f"{float(diagnostics.get('last_cycle_ms')):.2f}",
                "-" if diagnostics.get("avg_cycle_ms") is None else f"{float(diagnostics.get('avg_cycle_ms')):.2f}",
                _counters_summary(diagnostics.get("counters")),
            ]
        )

    widths = [len(header) for header in headers]
    for row in rows:
        for idx, value in enumerate(row):
            widths[idx] = max(widths[idx], len(value))

    def _format_row(row: list[str]) -> str:
        return " | ".join([value.ljust(widths[idx]) for idx, value in enumerate(row)])

    if not rows:
        return _format_row(headers) + "\n(no modules)"
    lines = [_format_row(headers)]
    lines.extend([_format_row(row) for row in rows])
    return "\n".join(lines)


def _select_socket_path(root: Path, socket_override: str | None) -> Path:
    oa_config, _ = _load_main_config(root)
    oa_config = _apply_config_deprecations(oa_config)
    control_cfg = dict(oa_config.get("control_socket") or {})
    configured_path = socket_override if socket_override else control_cfg.get("path")
    return resolve_control_socket_path(root, configured_path)


def _logbook_path(root: Path) -> Path:
    oa_config, _ = _load_main_config(root)
    oa_config = _apply_config_deprecations(oa_config)
    logbook_cfg = dict(oa_config.get("logbook") or {})
    path = Path(str(logbook_cfg.get("path", "state/events.log")))
    if not path.is_absolute():
        path = root / path
    return path


def format_logbook_text(entries: list[dict[str, Any]]) -> str:
    if not entries:
        return "(no logbook entries)"
    lines: list[str] = []
    for entry in entries:
        ts = float(entry.get("ts", 0.0))
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts > 0 else "-"
        level = str(entry.get("level", "INFO"))
        event_type = str(entry.get("event_type", "-"))
        module_id = str(entry.get("module_id") or "-")
        message = str(entry.get("message", ""))
        lines.append(f"{ts_str} {level} {event_type} {module_id} {message}")
    return "\n".join(lines)


def run_diagnostics(root: Path, args: argparse.Namespace) -> int:
    socket_path = _select_socket_path(root, args.socket_path)

    def _fetch_once() -> tuple[bool, dict[str, Any] | str]:
        payload: dict[str, Any] = {"cmd": "diagnostics"}
        if args.module_id:
            payload["module_id"] = args.module_id
        try:
            response = send_command(socket_path, payload)
        except RuntimeError as exc:
            return False, str(exc)
        if response.get("ok") is not True:
            return False, str(response.get("error", "diagnostics failed"))
        modules = dict(response.get("result", {}).get("modules") or {})
        if args.module_id:
            modules = {args.module_id: modules.get(args.module_id, {})}
        if args.degraded_only:
            modules = {
                module_id: payload
                for module_id, payload in modules.items()
                if (payload.get("diagnostics") or {}).get("health") != "ok"
            }
        runtime_metrics = dict(response.get("result", {}).get("runtime") or {})
        return True, {"modules": modules, "runtime": runtime_metrics}

    watch_seconds = float(args.watch_seconds or 0.0)
    if watch_seconds <= 0:
        ok, payload = _fetch_once()
        if not ok:
            print(str(payload))
            return 2
        modules = payload["modules"] if isinstance(payload, dict) else {}
        runtime_metrics = payload.get("runtime", {}) if isinstance(payload, dict) else {}
        if args.json_output:
            print(json.dumps({"modules": modules, "runtime": runtime_metrics}, indent=2, sort_keys=True))
        else:
            print(format_diagnostics_table(modules))
            if runtime_metrics:
                print("")
                print(f"runtime: {json.dumps(runtime_metrics, sort_keys=True)}")
        return 0

    try:
        while True:
            ok, payload = _fetch_once()
            if not ok:
                print(str(payload))
                return 2
            modules = payload["modules"] if isinstance(payload, dict) else {}
            runtime_metrics = payload.get("runtime", {}) if isinstance(payload, dict) else {}
            print(f"--- diagnostics {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
            if args.json_output:
                print(json.dumps({"modules": modules, "runtime": runtime_metrics}, indent=2, sort_keys=True))
            else:
                print(format_diagnostics_table(modules))
                if runtime_metrics:
                    print("")
                    print(f"runtime: {json.dumps(runtime_metrics, sort_keys=True)}")
            time.sleep(max(0.2, watch_seconds))
    except KeyboardInterrupt:
        return 0


def run_logbook(root: Path, args: argparse.Namespace) -> int:
    socket_path = _select_socket_path(root, args.socket_path)
    payload: dict[str, Any] = {"cmd": "logbook", "tail": int(args.tail)}
    if args.module_id:
        payload["module_id"] = args.module_id
    if args.event:
        payload["event"] = args.event
    if args.since_minutes is not None:
        payload["since_minutes"] = float(args.since_minutes)

    entries: list[dict[str, Any]]
    try:
        response = send_command(socket_path, payload)
        if response.get("ok") is not True:
            print(str(response.get("error", "logbook query failed")))
            return 2
        entries = list(response.get("result", {}).get("entries") or [])
    except RuntimeError:
        reader = LogbookReader(_logbook_path(root))
        since_ts = None
        if args.since_minutes is not None:
            since_ts = time.time() - float(args.since_minutes) * 60.0
        entries = reader.tail(
            n=int(args.tail),
            module_id=args.module_id,
            event=args.event,
            since_ts=since_ts,
        )

    if args.json_output:
        print(json.dumps({"entries": entries}, indent=2, sort_keys=True))
    else:
        print(format_logbook_text(entries))
    return 0


def _state_path(root: Path, module_id: str, path_override: str | None) -> Path:
    if path_override:
        return Path(path_override).resolve()
    return (root / "state" / f"{module_id}.json").resolve()


def run_state_dump(root: Path, args: argparse.Namespace) -> int:
    path = _state_path(root, str(args.module_id), args.path)
    if not path.exists():
        print(f"state file not found: {path}")
        return 2
    try:
        if bool(args.raw):
            print(path.read_text(encoding="utf-8"), end="")
            return 0
        payload = read_state(path)
    except Exception as exc:
        print(f"failed to read state: {exc}")
        return 2

    if bool(args.module_only) and bool(args.meta_only):
        print("invalid options: --module-only and --meta-only are mutually exclusive")
        return 2

    output: Any = payload
    if bool(args.module_only):
        output = payload.get("module_state", {})
    elif bool(args.meta_only):
        output = {key: value for key, value in payload.items() if key != "module_state"}

    output = mask_secrets(output)
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0


def _state_exit_code(result: StateValidationResult, *, strict: bool) -> int:
    if result.errors:
        return 2
    if result.warnings:
        return 2 if strict else 1
    return 0


def run_state_validate(root: Path, args: argparse.Namespace) -> int:
    path = _state_path(root, str(args.module_id), args.path)
    if not path.exists():
        output = {"ok": False, "warnings": [], "errors": [f"state file not found: {path}"]}
        if bool(args.json_output):
            print(json.dumps(output, indent=2, sort_keys=True))
        else:
            print(output["errors"][0])
        return 2
    try:
        payload = read_state(path)
    except Exception as exc:
        output = {"ok": False, "warnings": [], "errors": [f"failed to read state: {exc}"]}
        if bool(args.json_output):
            print(json.dumps(output, indent=2, sort_keys=True))
        else:
            print(output["errors"][0])
        return 2

    if bool(args.fix):
        fixed = fix_state_dict(payload)
        if fixed != payload:
            write_state_atomic(path, fixed)
            payload = fixed

    result = validate_state_dict(payload)
    strict_issues = strict_state_checks(payload)
    if bool(args.strict):
        result.errors.extend(strict_issues)
    else:
        result.warnings.extend(strict_issues)
    result.ok = len(result.errors) == 0

    if bool(args.json_output):
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    else:
        print(f"state validate: {'OK' if result.ok else 'ERROR'}")
        for warning in result.warnings:
            print(f"warning: {warning}")
        for err in result.errors:
            print(f"error: {err}")
        print(f"summary: warnings={len(result.warnings)} errors={len(result.errors)}")

    return _state_exit_code(result, strict=bool(args.strict))


def run_info(root: Path) -> int:
    oa_config, config_path = _load_main_config(root)
    oa_config = _apply_config_deprecations(oa_config)
    control_cfg = dict(oa_config.get("control_socket") or {})
    socket_path = resolve_control_socket_path(root, control_cfg.get("path"))
    payload = {
        "oa_version": OA_VERSION,
        "module_api_version": MODULE_API_VERSION,
        "python_version": sys.version.split()[0],
        "config_path": str(config_path),
        "socket_path": str(socket_path),
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def main() -> int:
    root = Path(__file__).resolve().parent
    parser = build_parser()
    args = parser.parse_args()
    if args.command == "run":
        return run_daemon(root, args)
    if args.command == "ctl":
        return run_ctl(root, args)
    if args.command == "diagnostics":
        return run_diagnostics(root, args)
    if args.command == "logbook":
        return run_logbook(root, args)
    if args.command == "state":
        if args.state_action == "dump":
            return run_state_dump(root, args)
        if args.state_action == "validate":
            return run_state_validate(root, args)
        return 2
    if args.command in {"info", "version"}:
        return run_info(root)
    if args.command == "validate-config":
        report = validate_all(
            root / "config",
            only_modules=args.module_ids,
            strict=bool(args.strict),
            registry=build_default_registry(),
        )
        if args.json_output:
            print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
        else:
            print(render_report(report, print_normalized=bool(args.print_normalized)))
        return report_exit_code(report, strict=bool(args.strict))
    if args.command == "validate-modules":
        module_ids = discover_local_modules("modules_local")
        report: dict[str, Any] = {"contract_version": 1, "modules": {}, "ok": True}
        for module_id in module_ids:
            errors: list[str] = []
            warnings: list[str] = []
            try:
                module_obj = importlib.import_module(f"modules.{module_id}")
                candidate: Any = None
                if hasattr(module_obj, "create_module") and callable(getattr(module_obj, "create_module")):
                    factory = getattr(module_obj, "create_module")
                    try:
                        candidate = factory(module_id=module_id, runtime=None, config={})
                    except TypeError:
                        try:
                            candidate = factory(runtime=None, config={})
                        except TypeError:
                            candidate = factory()
                else:
                    for _, cls in inspect.getmembers(module_obj, inspect.isclass):
                        if cls is BaseModule:
                            continue
                        if not issubclass(cls, BaseModule):
                            continue
                        if cls.__module__ != module_obj.__name__:
                            continue
                        candidate = cls()
                        break
                if candidate is None:
                    raise ValueError("no module class/factory found")
                result = check_module_conformance(candidate)
                errors.extend(result.errors)
                warnings.extend(result.warnings)
            except Exception as exc:
                errors.append(str(exc))

            module_ok = len(errors) == 0
            if not module_ok:
                report["ok"] = False
            report["modules"][module_id] = {"ok": module_ok, "errors": errors, "warnings": warnings}

        if args.json_output:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            print(f"contract_version: {report['contract_version']}")
            for module_id in sorted(report["modules"].keys()):
                item = report["modules"][module_id]
                state = "OK" if item["ok"] else "ERROR"
                print(f"module {module_id}: {state}")
                for err in item["errors"]:
                    print(f"  error: {err}")
                for warning in item["warnings"]:
                    print(f"  warning: {warning}")
            print(f"summary: modules={len(report['modules'])} ok={report['ok']}")
        return 0 if report["ok"] else 2

    oa_config, manager = create_manager(root)
    manager.start_enabled(list(oa_config.get("enabled_modules", [])))

    try:
        result = run_command(manager, args)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        LOG.exception("command failed")
        print(json.dumps({"error": str(exc)}, indent=2, sort_keys=True))
        return 1
    finally:
        manager.stop_all()
        manager.runtime.close()


if __name__ == "__main__":
    raise SystemExit(main())
