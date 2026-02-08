"""Runtime container for shared event bus and services."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .event_bus import EventBus
from .logbook import LogbookReader, LogbookWriter
from .services import ServiceRegistry

LOG = logging.getLogger("oa.runtime")
LOGBOOK_LOG = logging.getLogger("oa.logbook")


class OARuntime:
    """Shared runtime wiring for modules and manager."""

    def __init__(self, config: dict[str, Any]) -> None:
        self._root_path = Path(str(config.get("_root_path", ".")))
        diag_cfg = dict(config.get("diagnostics") or {})
        self.diagnostics_cfg = {
            "heartbeat_stale_seconds": float(diag_cfg.get("heartbeat_stale_seconds", 30.0)),
            "error_grace_seconds": float(diag_cfg.get("error_grace_seconds", 60.0)),
            "cycle_degraded_ms": float(diag_cfg.get("cycle_degraded_ms", 5000.0)),
        }

        event_cfg = dict(config.get("event_bus") or {})
        self.event_bus = EventBus(
            enabled=bool(event_cfg.get("enabled", True)),
            async_publish=bool(event_cfg.get("async_publish", True)),
            queue_size=int(event_cfg.get("queue_size", 2048)),
            worker_threads=int(event_cfg.get("worker_threads", 1)),
        )

        services_cfg = dict(config.get("services") or {})
        self.services = ServiceRegistry(
            async_call=bool(services_cfg.get("async_call", False)),
            queue_size=int(services_cfg.get("queue_size", 256)),
            worker_threads=int(services_cfg.get("worker_threads", 1)),
        )
        logbook_cfg = dict(config.get("logbook") or {})
        self.logbook_enabled = bool(logbook_cfg.get("enabled", True))
        self.logbook_include_data = bool(logbook_cfg.get("include_data", True))
        logbook_path = Path(str(logbook_cfg.get("path", "state/events.log")))
        if not logbook_path.is_absolute():
            logbook_path = self._root_path / logbook_path
        self.logbook_writer: LogbookWriter | None = None
        self.logbook_reader: LogbookReader | None = None
        self._logbook_subscriptions = []
        if self.logbook_enabled:
            self.logbook_writer = LogbookWriter(
                logbook_path,
                max_lines=int(logbook_cfg.get("max_lines", 5000)),
                retention_days=(float(logbook_cfg["retention_days"]) if "retention_days" in logbook_cfg else None),
                flush_each_write=bool(logbook_cfg.get("flush_each_write", True)),
            )
            self.logbook_reader = LogbookReader(logbook_path)
        self._manager: Any = None

    @property
    def manager(self) -> Any:
        return self._manager

    def set_manager(self, manager: Any) -> None:
        self._manager = manager
        self._register_core_services()
        self._register_logbook_subscribers()

    def close(self) -> None:
        if self.logbook_writer is not None:
            self.logbook_writer.trim()
        for subscription in list(self._logbook_subscriptions):
            self.event_bus.unsubscribe(subscription)
        self._logbook_subscriptions.clear()
        self.services.stop()
        self.event_bus.stop()

    def metrics(self) -> dict[str, Any]:
        return {
            "event_bus": self.event_bus.stats(),
            "services": self.services.stats(),
            "logbook_enabled": bool(self.logbook_enabled),
        }

    def _register_core_services(self) -> None:
        assert self._manager is not None
        for service_name in [
            "module.enable",
            "module.disable",
            "module.reload_config",
            "module.hot_reload",
            "module.upgrade",
            "module.status",
            "module.list",
            "logbook.tail",
        ]:
            self.services.unregister(service_name)

        self.services.register(
            "module.enable",
            lambda module_id: self._manager.enable_module(module_id),
            description="Enable one module by id",
            schema={"module_id": "str"},
        )
        self.services.register(
            "module.disable",
            lambda module_id: self._manager.disable_module(module_id),
            description="Disable one module by id",
            schema={"module_id": "str"},
        )
        self.services.register(
            "module.reload_config",
            lambda module_id: self._manager.reload_config(module_id),
            description="Reload module config",
            schema={"module_id": "str"},
        )
        self.services.register(
            "module.hot_reload",
            lambda module_id: self._manager.hot_reload_module(module_id),
            description="Hot reload module code",
            schema={"module_id": "str"},
        )
        self.services.register(
            "module.upgrade",
            lambda module_id: self._manager.upgrade_module(module_id),
            description="Upgrade one module",
            schema={"module_id": "str"},
        )
        self.services.register(
            "module.status",
            lambda module_id=None, include_diagnostics=True, include_registry=False: self._manager.status(
                module_id,
                include_diagnostics=include_diagnostics,
                include_registry=include_registry,
            ),
            description="Read module status",
            schema={"module_id": "str|None", "include_diagnostics": "bool", "include_registry": "bool"},
        )
        self.services.register(
            "module.list",
            lambda include_diagnostics=False, include_registry=False, include_source=False: self._manager.list_modules(
                include_diagnostics=include_diagnostics,
                include_registry=include_registry,
                include_source=include_source,
            ),
            description="List registered modules",
            schema={"include_diagnostics": "bool", "include_registry": "bool", "include_source": "bool"},
        )
        self.services.register(
            "logbook.tail",
            lambda tail=100, module_id=None, event=None, since_ts=None: self._logbook_tail(
                tail=int(tail),
                module_id=module_id,
                event=event,
                since_ts=since_ts,
            ),
            description="Read logbook entries",
            schema={"tail": "int", "module_id": "str|None", "event": "str|None", "since_ts": "float|None"},
        )

        LOG.info("runtime core services registered")

    def _register_logbook_subscribers(self) -> None:
        if not self.logbook_enabled:
            return
        event_types = [
            "module.enabled",
            "module.disabled",
            "module.started",
            "module.stopped",
            "module.upgraded",
            "module.hot_reloaded",
            "module.config_reloaded",
            "module.error",
            "plugin.loaded",
            "plugin.incompatible",
            "runtime.deprecated",
        ]
        for event_type in event_types:
            subscription = self.event_bus.subscribe(event_type, self._on_logbook_event)
            self._logbook_subscriptions.append(subscription)

    def _on_logbook_event(self, event: Any) -> None:
        if self.logbook_writer is None:
            return
        payload = dict(event.data or {})
        module_id = payload.get("module_id")
        level = self._event_level(event.event_type, payload)
        message = self._event_message(event.event_type, payload)
        entry: dict[str, Any] = {
            "ts": float(event.ts),
            "level": level,
            "event_type": event.event_type,
            "module_id": module_id,
            "message": message,
            "data": payload if self.logbook_include_data else {},
        }
        try:
            self.logbook_writer.append(entry)
        except Exception:
            LOGBOOK_LOG.exception("failed to append logbook entry")

    def _event_level(self, event_type: str, payload: dict[str, Any]) -> str:
        if event_type == "module.error":
            return "ERROR"
        if event_type == "plugin.incompatible":
            return "ERROR"
        if event_type == "runtime.deprecated":
            return "WARNING"
        if event_type == "module.config_reloaded" and bool(payload.get("requires_restart")):
            return "WARNING"
        return "INFO"

    def _event_message(self, event_type: str, payload: dict[str, Any]) -> str:
        module_id = str(payload.get("module_id", "unknown"))
        if event_type == "module.enabled":
            return f"module {module_id} enabled"
        if event_type == "module.disabled":
            return f"module {module_id} disabled"
        if event_type == "module.started":
            return f"module {module_id} started"
        if event_type == "module.stopped":
            return f"module {module_id} stopped"
        if event_type == "module.upgraded":
            from_version = payload.get("from_version", "unknown")
            to_version = payload.get("to_version", "unknown")
            return f"module {module_id} upgraded {from_version}->{to_version}"
        if event_type == "module.hot_reloaded":
            return f"module {module_id} hot reloaded"
        if event_type == "module.config_reloaded":
            if payload.get("requires_restart"):
                return f"module {module_id} config reloaded with restart"
            return f"module {module_id} config reloaded live"
        if event_type == "module.error":
            return str(payload.get("error") or f"module {module_id} error")
        if event_type == "plugin.loaded":
            return f"plugin for {module_id} loaded"
        if event_type == "plugin.incompatible":
            return str(payload.get("reason") or f"plugin {module_id} incompatible")
        if event_type == "runtime.deprecated":
            key = payload.get("key", "unknown")
            message = payload.get("message", "")
            return f"deprecation {key}: {message}"
        return f"{event_type} for {module_id}"

    def _logbook_tail(
        self,
        *,
        tail: int = 100,
        module_id: str | None = None,
        event: str | None = None,
        since_ts: float | None = None,
    ) -> list[dict[str, Any]]:
        if self.logbook_reader is None:
            return []
        return self.logbook_reader.tail(
            n=max(1, int(tail)),
            module_id=module_id,
            event=event,
            since_ts=since_ts,
        )
