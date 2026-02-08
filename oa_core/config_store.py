"""Config and state persistence helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from .utils import atomic_write_json, ensure_dir, read_json

DEFAULT_STATE_SCHEMA_VERSION = 1


class ConfigStore:
    def __init__(self, config_dir: Path, state_dir: Path) -> None:
        self.config_dir = config_dir
        self.state_dir = state_dir
        ensure_dir(self.config_dir)
        ensure_dir(self.state_dir)
        self.default_state_schema_version = int(DEFAULT_STATE_SCHEMA_VERSION)

    def module_config_path(self, file_name: str) -> Path:
        return self.config_dir / file_name

    def state_path(self, module_id: str) -> Path:
        return self.state_dir / f"{module_id}.json"

    def load_module_config(self, file_name: str) -> Dict[str, Any]:
        path = self.module_config_path(file_name)
        return read_json(path, default={})

    def load_module_state(self, module_id: str) -> Dict[str, Any]:
        payload = self.read_raw_module_state(module_id)
        if not isinstance(payload, dict):
            payload = {}
        payload.setdefault("state_schema_version", self.default_state_schema_version)
        payload.setdefault("installed_version", "0.0.0")
        payload.setdefault("installed_date", "1970-01-01")
        payload.setdefault("last_upgrade_ts", 0.0)
        payload.setdefault("module_state", {})
        if not isinstance(payload.get("module_state"), dict):
            payload["module_state"] = {}
        return payload

    def read_raw_module_state(self, module_id: str) -> Dict[str, Any]:
        payload = read_json(self.state_path(module_id), default={})
        if not isinstance(payload, dict):
            return {}
        return dict(payload)

    def save_module_state(self, module_id: str, payload: Dict[str, Any]) -> None:
        out = dict(payload)
        out.setdefault("state_schema_version", self.default_state_schema_version)
        out.setdefault("installed_version", "0.0.0")
        out.setdefault("installed_date", "1970-01-01")
        out.setdefault("last_upgrade_ts", 0.0)
        out.setdefault("module_state", {})
        if not isinstance(out.get("module_state"), dict):
            out["module_state"] = {}
        atomic_write_json(self.state_path(module_id), out)

    def save_module_config(self, file_name: str, payload: Dict[str, Any]) -> None:
        atomic_write_json(self.module_config_path(file_name), payload)
