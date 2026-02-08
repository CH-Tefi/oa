"""Module definitions and global registry state store."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .exceptions import ModuleNotFoundError
from .utils import atomic_write_json, now_ts, read_json

LOG = logging.getLogger("oa.registry")


@dataclass(frozen=True)
class ModuleDefinition:
    module_id: str
    class_name: str
    config_file: str


class ModuleRegistry:
    def __init__(self) -> None:
        self._defs: dict[str, ModuleDefinition] = {}

    def register(self, definition: ModuleDefinition) -> None:
        self._defs[definition.module_id] = definition

    def get(self, module_id: str) -> ModuleDefinition:
        if module_id not in self._defs:
            raise ModuleNotFoundError(f"unknown module id: {module_id}")
        return self._defs[module_id]

    def list_ids(self) -> list[str]:
        return sorted(self._defs.keys())


class RegistryStore:
    """Persist global module runtime overview in one registry.json file."""

    def __init__(
        self,
        path: Path,
        *,
        enabled: bool = True,
        persist_interval_seconds: float = 5.0,
    ) -> None:
        self.path = path
        self.enabled = enabled
        self.persist_interval_seconds = max(0.0, float(persist_interval_seconds))
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {
            "schema_version": 1,
            "updated_ts": 0.0,
            "modules": {},
        }
        self._last_saved_ts = 0.0
        if self.enabled:
            self.load()

    def load(self) -> None:
        if not self.enabled:
            return
        payload = read_json(self.path, default={})
        with self._lock:
            modules = payload.get("modules")
            self._state = {
                "schema_version": int(payload.get("schema_version", 1)),
                "updated_ts": float(payload.get("updated_ts", 0.0)),
                "modules": dict(modules) if isinstance(modules, dict) else {},
            }

    def save(self, *, force: bool = False) -> None:
        if not self.enabled:
            return
        with self._lock:
            now = now_ts()
            if not force and self.persist_interval_seconds > 0:
                if (now - self._last_saved_ts) < self.persist_interval_seconds:
                    return
            self._state["updated_ts"] = now
            atomic_write_json(self.path, self._state)
            self._last_saved_ts = now
        LOG.debug("registry saved to %s", self.path)

    def flush(self) -> None:
        self.save(force=True)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            modules = {module_id: dict(entry) for module_id, entry in self._state["modules"].items()}
            return {
                "schema_version": int(self._state.get("schema_version", 1)),
                "updated_ts": float(self._state.get("updated_ts", 0.0)),
                "modules": modules,
            }

    def update_module(self, module_id: str, **fields: Any) -> None:
        if not self.enabled:
            return
        with self._lock:
            modules = self._state.setdefault("modules", {})
            current = dict(
                modules.get(module_id)
                or {
                    "installed": False,
                    "enabled": False,
                    "running": False,
                    "installed_version": "0.0.0",
                    "installed_date": "1970-01-01",
                    "last_seen_ts": 0.0,
                    "last_start_ts": 0.0,
                    "last_stop_ts": 0.0,
                    "last_error_ts": 0.0,
                    "last_error": None,
                }
            )
            current.update(fields)
            current["last_seen_ts"] = now_ts()
            modules[module_id] = current
        LOG.debug("registry updated for module %s fields=%s", module_id, sorted(fields.keys()))
        self.save(force=False)

    def enabled_modules(self) -> list[str]:
        if not self.enabled:
            return []
        with self._lock:
            modules = self._state.get("modules", {})
            return sorted([module_id for module_id, data in modules.items() if bool(data.get("enabled"))])

    def get_module(self, module_id: str) -> dict[str, Any] | None:
        if not self.enabled:
            return None
        with self._lock:
            entry = self._state.get("modules", {}).get(module_id)
            if entry is None:
                return None
            return dict(entry)


def build_default_registry() -> ModuleRegistry:
    return ModuleRegistry()
