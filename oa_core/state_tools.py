"""State dump and validation tools."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config_store import DEFAULT_STATE_SCHEMA_VERSION
from .utils import atomic_write_json, parse_semver

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass
class StateValidationResult:
    ok: bool = True
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }


def read_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(path)
    with path.open("r", encoding="utf-8") as file_obj:
        payload = json.load(file_obj)
    if not isinstance(payload, dict):
        raise ValueError("state JSON must be object")
    return dict(payload)


def validate_state_dict(payload: dict[str, Any]) -> StateValidationResult:
    result = StateValidationResult(ok=True)
    required = [
        "state_schema_version",
        "installed_version",
        "installed_date",
        "last_upgrade_ts",
        "module_state",
    ]
    for key in required:
        if key not in payload:
            result.errors.append(f"missing required key: {key}")

    if "state_schema_version" in payload and not isinstance(payload.get("state_schema_version"), int):
        result.errors.append("state_schema_version must be int")
    if "installed_version" in payload and not isinstance(payload.get("installed_version"), str):
        result.errors.append("installed_version must be str")
    if "installed_date" in payload:
        installed_date = payload.get("installed_date")
        if not isinstance(installed_date, str):
            result.errors.append("installed_date must be str")
        elif not _DATE_RE.match(installed_date):
            result.warnings.append("installed_date should match YYYY-MM-DD")
    if "last_upgrade_ts" in payload and not isinstance(payload.get("last_upgrade_ts"), (int, float)):
        result.errors.append("last_upgrade_ts must be number")
    if "module_state" in payload and not isinstance(payload.get("module_state"), dict):
        result.errors.append("module_state must be object")

    result.ok = len(result.errors) == 0
    return result


def strict_state_checks(payload: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    version = payload.get("state_schema_version")
    if isinstance(version, int) and version != int(DEFAULT_STATE_SCHEMA_VERSION):
        errors.append(
            f"state_schema_version mismatch: file={version}, expected={DEFAULT_STATE_SCHEMA_VERSION}"
        )
    installed_version = payload.get("installed_version")
    if isinstance(installed_version, str):
        try:
            parse_semver(installed_version)
        except ValueError:
            errors.append(f"installed_version is not semver-compatible: {installed_version}")
    return errors


def fix_state_dict(payload: dict[str, Any]) -> dict[str, Any]:
    out = dict(payload)
    if "state_schema_version" not in out:
        out["state_schema_version"] = int(DEFAULT_STATE_SCHEMA_VERSION)
    if "module_state" not in out or not isinstance(out.get("module_state"), dict):
        out["module_state"] = {}
    return out


def write_state_atomic(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(path, payload)


def mask_secrets(payload: Any) -> Any:
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        for key, value in payload.items():
            key_lower = str(key).lower()
            if any(token in key_lower for token in ["api_key", "secret", "token"]):
                out[key] = "***"
            else:
                out[key] = mask_secrets(value)
        return out
    if isinstance(payload, list):
        return [mask_secrets(item) for item in payload]
    return payload
