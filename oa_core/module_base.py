"""Base module API and default thread lifecycle."""

from __future__ import annotations

import threading
import time
from typing import Any

from .event_bus import Subscription
from .manifest import ModuleManifest
from .utils import is_version_newer


class BaseModule:
    """Common module contract with thread lifecycle and runtime config."""

    module_id: str = "base"
    version: str = "0.0.0"
    version_date: str = "1970-01-01"
    requires_services: list[str] = []
    optional_services: list[str] = []
    requires_modules: list[str] = []
    optional_modules: list[str] = []
    dependency_policy: str = "strict"
    dependency_wait_timeout_s: float = 10.0
    source_capabilities: list[str] = []
    deprecated: bool = False
    deprecation_note: str = ""

    def __init__(self) -> None:
        self.is_enabled: bool = False
        self._running: bool = False
        self._last_error: str = ""
        self._started_ts: float | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._cfg_lock = threading.RLock()
        self._config: dict[str, Any] = {}
        self._manager: Any = None
        self.runtime: Any = None
        self._subscriptions: list[Subscription] = []
        self._registered_services: list[str] = []
        self._diag_lock = threading.RLock()
        self._diagnostics: dict[str, Any] = {
            "last_heartbeat_ts": 0.0,
            "last_ok_ts": 0.0,
            "last_error_ts": 0.0,
            "last_error": None,
            "loop_count": 0,
            "last_cycle_ms": None,
            "avg_cycle_ms": None,
            "counters": {},
            "health": "ok",
            "_cycle_samples": 0,
        }

    def set_manager(self, manager: Any) -> None:
        self._manager = manager

    def set_runtime(self, runtime: Any) -> None:
        self.runtime = runtime

    def on_load(self) -> None:
        """Called by manager after module is loaded."""

    def on_unload(self) -> None:
        """Called by manager before module is unloaded."""

        if self.runtime is None:
            return
        for subscription in list(self._subscriptions):
            self.runtime.event_bus.unsubscribe(subscription)
        self._subscriptions.clear()
        for service_name in list(self._registered_services):
            self.runtime.services.unregister(service_name)
        self._registered_services.clear()

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def diff_config(self, old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
        changed_keys = sorted(
            {
                key
                for key in set(old.keys()) | set(new.keys())
                if old.get(key) != new.get(key)
            }
        )
        if not changed_keys:
            return {"changed_keys": [], "requires_restart": False, "reason": "no changes"}
        non_live_keys = [key for key in changed_keys if key != "log_level"]
        if non_live_keys:
            return {
                "changed_keys": changed_keys,
                "requires_restart": True,
                "reason": "non-live keys changed",
            }
        return {
            "changed_keys": changed_keys,
            "requires_restart": False,
            "reason": "live-reloadable keys changed",
        }

    def reload_config(self, cfg: dict[str, Any]) -> None:
        validated = self.load_config(cfg)
        with self._cfg_lock:
            self._config = validated

    def get_config(self) -> dict[str, Any]:
        with self._cfg_lock:
            return dict(self._config)

    def start(self) -> None:
        if self._running:
            self.is_enabled = True
            return
        self._stop_event.clear()
        self._last_error = ""
        self._running = True
        self.is_enabled = True
        self._started_ts = time.time()
        self._thread = threading.Thread(
            target=self._run_guarded,
            name=f"module-{self.module_id}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self.is_enabled = False
        if not self._running:
            return
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._running = False
        self._thread = None

    def _run_guarded(self) -> None:
        try:
            self.run()
        except Exception as exc:
            self.set_error(exc)
        finally:
            self._running = False

    def run(self) -> None:
        while not self._stop_event.wait(1.0):
            continue

    def status(self) -> dict[str, Any]:
        uptime = 0.0
        if self._started_ts is not None and self._running:
            uptime = max(0.0, time.time() - self._started_ts)
        health = str(self.diagnostics().get("health", "ok"))
        return {
            "module_id": self.module_id,
            "enabled": self.is_enabled,
            "running": self._running,
            "version": self.version,
            "version_date": self.version_date,
            "last_error": self._last_error,
            "uptime": uptime,
            "health": health,
        }

    def diagnostics(self) -> dict[str, Any]:
        with self._diag_lock:
            diag = {
                "last_heartbeat_ts": float(self._diagnostics["last_heartbeat_ts"]),
                "last_ok_ts": float(self._diagnostics["last_ok_ts"]),
                "last_error_ts": float(self._diagnostics["last_error_ts"]),
                "last_error": self._diagnostics["last_error"],
                "loop_count": int(self._diagnostics["loop_count"]),
                "last_cycle_ms": self._diagnostics["last_cycle_ms"],
                "avg_cycle_ms": self._diagnostics["avg_cycle_ms"],
                "counters": dict(self._diagnostics["counters"]),
                "health": "ok",
            }

        now = time.time()
        heartbeat_stale_seconds = 30.0
        error_grace_seconds = 60.0
        cycle_degraded_ms = 5_000.0
        if self.runtime is not None:
            cfg = getattr(self.runtime, "diagnostics_cfg", {}) or {}
            heartbeat_stale_seconds = float(cfg.get("heartbeat_stale_seconds", heartbeat_stale_seconds))
            error_grace_seconds = float(cfg.get("error_grace_seconds", error_grace_seconds))
            cycle_degraded_ms = float(cfg.get("cycle_degraded_ms", cycle_degraded_ms))

        expected_interval = self.get_config().get("interval_seconds")
        if isinstance(expected_interval, (int, float)) and expected_interval > 0:
            heartbeat_stale_seconds = max(heartbeat_stale_seconds, 2.0 * float(expected_interval))

        if diag["last_error_ts"] > 0 and (now - float(diag["last_error_ts"])) <= error_grace_seconds:
            diag["health"] = "error"
            return diag

        last_hb = float(diag["last_heartbeat_ts"])
        if last_hb > 0 and (now - last_hb) > heartbeat_stale_seconds:
            diag["health"] = "degraded"
            return diag

        last_cycle = diag["last_cycle_ms"]
        if isinstance(last_cycle, (int, float)) and float(last_cycle) > cycle_degraded_ms:
            diag["health"] = "degraded"
            return diag

        diag["health"] = "ok"
        return diag

    def needs_upgrade(self, from_version: str, to_version: str) -> bool:
        return is_version_newer(from_version, to_version)

    def upgrade(self, from_version: str, to_version: str, context: Any) -> None:
        del from_version, to_version, context

    def export_state(self) -> dict[str, Any]:
        return {}

    def import_state(self, state: dict[str, Any]) -> None:
        del state

    def migrate_state_schema(self, from_version: int, to_version: int, state: dict[str, Any]) -> dict[str, Any]:
        """Migrate persisted module state schema.

        Default behaviour is idempotent for same-version and explicit otherwise.
        """

        if int(from_version) == int(to_version):
            return dict(state)
        raise ValueError(
            f"state schema migration not implemented for module={self.module_id}: {from_version}->{to_version}"
        )

    def get_manifest(self) -> ModuleManifest:
        """Return module manifest as unified metadata view."""

        manifest = ModuleManifest(
            module_id=str(self.module_id),
            version=str(self.version),
            version_date=str(self.version_date),
            source_capabilities=[str(item) for item in list(self.source_capabilities)],
            requires_services=[str(item) for item in list(self.requires_services)],
            optional_services=[str(item) for item in list(self.optional_services)],
            requires_modules=[str(item) for item in list(self.requires_modules)],
            optional_modules=[str(item) for item in list(self.optional_modules)],
            dependency_policy=str(self.dependency_policy),
            dependency_wait_timeout_s=float(self.dependency_wait_timeout_s),
            deprecated=bool(self.deprecated),
            deprecation_note=str(self.deprecation_note),
        )
        manifest.validate()
        return manifest

    def emit(self, event_type: str, data: dict) -> None:
        if self.runtime is None:
            return
        self.runtime.event_bus.publish(event_type=event_type, data=data, source=self.module_id)

    def event_subscribe(self, event_type: str, handler: Any) -> Subscription:
        if self.runtime is None:
            raise RuntimeError("runtime not configured")
        subscription = self.runtime.event_bus.subscribe(event_type, handler)
        self._subscriptions.append(subscription)
        return subscription

    def event_unsubscribe(self, subscription: Subscription) -> None:
        if self.runtime is None:
            return
        self.runtime.event_bus.unsubscribe(subscription)
        if subscription in self._subscriptions:
            self._subscriptions.remove(subscription)

    def service_register(
        self,
        name: str,
        func: Any,
        *,
        description: str = "",
        schema: dict | None = None,
    ) -> None:
        if self.runtime is None:
            raise RuntimeError("runtime not configured")
        self.runtime.services.register(name=name, func=func, description=description, schema=schema)
        self._registered_services.append(name)

    def service_unregister(self, name: str) -> None:
        if self.runtime is None:
            return
        self.runtime.services.unregister(name)
        if name in self._registered_services:
            self._registered_services.remove(name)

    def service_call(self, name: str, **kwargs: Any) -> Any:
        if self.runtime is None:
            raise RuntimeError("runtime not configured")
        return self.runtime.services.call(name, **kwargs)

    def heartbeat(self, ok: bool = True) -> None:
        now = time.time()
        with self._diag_lock:
            self._diagnostics["last_heartbeat_ts"] = now
            self._diagnostics["loop_count"] = int(self._diagnostics["loop_count"]) + 1
            if ok:
                self._diagnostics["last_ok_ts"] = now

    def set_cycle_time(self, ms: float) -> None:
        with self._diag_lock:
            self._diagnostics["last_cycle_ms"] = float(ms)
            samples = int(self._diagnostics["_cycle_samples"]) + 1
            prev_avg = self._diagnostics["avg_cycle_ms"]
            if prev_avg is None:
                avg = float(ms)
            else:
                avg = ((float(prev_avg) * (samples - 1)) + float(ms)) / samples
            self._diagnostics["avg_cycle_ms"] = avg
            self._diagnostics["_cycle_samples"] = samples

    def inc_counter(self, name: str, n: int = 1) -> None:
        with self._diag_lock:
            counters = dict(self._diagnostics["counters"])
            counters[name] = int(counters.get(name, 0)) + int(n)
            self._diagnostics["counters"] = counters

    def set_error(self, err: Exception | str) -> None:
        now = time.time()
        with self._diag_lock:
            self._diagnostics["last_error"] = str(err)
            self._diagnostics["last_error_ts"] = now
            self._last_error = str(err)
