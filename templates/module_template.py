"""Golden OA module template.

Replace placeholders:
- __MODULE_CLASS__
- __MODULE_ID__
- __VERSION_DATE__
"""

from __future__ import annotations

import logging
import time
from typing import Any

from oa_core.logging_setup import parse_log_level
from oa_core.module_base import BaseModule


class __MODULE_CLASS__(BaseModule):
    """Template module with safe defaults for OA runtime."""

    module_id = "__MODULE_ID__"
    version = "1.0.0"
    version_date = "__VERSION_DATE__"

    requires_services: list[str] = []
    optional_services: list[str] = []
    dependency_policy = "strict"
    dependency_wait_timeout_s = 10.0

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._ticks = 0
        self._last_payload: dict[str, Any] = {}

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(cfg, dict):
            raise ValueError("config must be object")
        loop_interval_s = float(cfg.get("loop_interval_s", 1.0))
        if loop_interval_s <= 0:
            raise ValueError("loop_interval_s must be > 0")
        dependency_policy = str(cfg.get("dependency_policy", self.dependency_policy)).strip().lower()
        if dependency_policy not in {"strict", "degraded"}:
            raise ValueError("dependency_policy must be strict|degraded")
        dependency_wait_timeout_s = float(cfg.get("dependency_wait_timeout_s", self.dependency_wait_timeout_s))
        if dependency_wait_timeout_s < 0:
            raise ValueError("dependency_wait_timeout_s must be >= 0")
        log_level = str(cfg.get("log_level", "INFO")).upper()
        return {
            "enabled": bool(cfg.get("enabled", False)),
            "log_level": log_level,
            "loop_interval_s": loop_interval_s,
            "dependency_policy": dependency_policy,
            "dependency_wait_timeout_s": dependency_wait_timeout_s,
        }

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
        non_live = [key for key in changed_keys if key != "log_level"]
        if non_live:
            return {
                "changed_keys": changed_keys,
                "requires_restart": True,
                "reason": "safe default: non log_level change requires restart",
            }
        return {
            "changed_keys": changed_keys,
            "requires_restart": False,
            "reason": "log_level updated live",
        }

    def reload_config(self, cfg: dict[str, Any]) -> None:
        super().reload_config(cfg)
        normalized = self.get_config()
        default_level = logging.getLogger("oa").getEffectiveLevel() or logging.INFO
        level = parse_log_level(normalized.get("log_level"), default_level)
        self.log.setLevel(level)

    def on_load(self) -> None:
        self.register_service(
            f"{self.module_id}.do_thing",
            self._svc_do_thing,
            description=f"Execute one action in {self.module_id}",
            schema={"payload": "dict|None"},
        )

    def on_unload(self) -> None:
        super().on_unload()

    def run(self) -> None:
        while not self._stop_event.is_set():
            interval = float(self.get_config().get("loop_interval_s", 1.0))
            cycle_start = time.perf_counter()
            try:
                self._run_cycle()
                self.heartbeat(ok=True)
            except Exception as exc:
                self.heartbeat(ok=False)
                self.set_error(exc)
                self.log.exception("cycle failed")
                self._stop_event.wait(min(2.0, interval))
            finally:
                cycle_ms = (time.perf_counter() - cycle_start) * 1000.0
                self.set_cycle_time(cycle_ms)
                self.inc_counter("cycles_total")
            self._stop_event.wait(interval)

    def _run_cycle(self) -> None:
        self._ticks += 1
        self.inc_counter("work_items", 1)
        payload = {"ticks": self._ticks}
        self._last_payload = payload
        self.emit_module_event(f"{self.module_id}.tick", payload)

    def status(self) -> dict[str, Any]:
        payload = super().status()
        payload["ticks"] = self._ticks
        payload["last_payload"] = dict(self._last_payload)
        return payload

    def emit_module_event(self, event_type: str, data: dict[str, Any]) -> None:
        self.emit(event_type, data)

    def register_service(
        self,
        name: str,
        func: Any,
        *,
        description: str = "",
        schema: dict | None = None,
    ) -> None:
        self.service_register(name, func, description=description, schema=schema)

    def call_service(self, name: str, **kwargs: Any) -> Any:
        return self.service_call(name, **kwargs)

    def _svc_do_thing(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("payload must be object")
        self.inc_counter("service_calls")
        result = {
            "ok": True,
            "module_id": self.module_id,
            "payload": payload or {},
            "ticks": self._ticks,
        }
        self.emit_module_event(f"{self.module_id}.service_called", {"service": "do_thing"})
        return result
