"""Module manifest definitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ModuleManifest:
    """Unified module metadata contract."""

    module_id: str
    version: str
    version_date: str
    source_capabilities: list[str] = field(default_factory=list)
    requires_services: list[str] = field(default_factory=list)
    optional_services: list[str] = field(default_factory=list)
    requires_modules: list[str] = field(default_factory=list)
    optional_modules: list[str] = field(default_factory=list)
    dependency_policy: str = "strict"
    dependency_wait_timeout_s: float = 10.0
    deprecated: bool = False
    deprecation_note: str = ""

    def validate(self) -> None:
        if not isinstance(self.module_id, str) or self.module_id.strip() == "":
            raise ValueError("manifest.module_id must be non-empty str")
        if not isinstance(self.version, str) or self.version.strip() == "":
            raise ValueError("manifest.version must be non-empty str")
        if not isinstance(self.version_date, str) or self.version_date.strip() == "":
            raise ValueError("manifest.version_date must be non-empty str")
        if self.dependency_policy not in {"strict", "degraded"}:
            raise ValueError("manifest.dependency_policy must be strict|degraded")
        if not isinstance(self.dependency_wait_timeout_s, (int, float)):
            raise ValueError("manifest.dependency_wait_timeout_s must be float")
        if float(self.dependency_wait_timeout_s) < 0:
            raise ValueError("manifest.dependency_wait_timeout_s must be >= 0")
        for name in [
            "source_capabilities",
            "requires_services",
            "optional_services",
            "requires_modules",
            "optional_modules",
        ]:
            value = getattr(self, name)
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError(f"manifest.{name} must be list[str]")
        if not isinstance(self.deprecated, bool):
            raise ValueError("manifest.deprecated must be bool")
        if not isinstance(self.deprecation_note, str):
            raise ValueError("manifest.deprecation_note must be str")

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return {
            "module_id": self.module_id,
            "version": self.version,
            "version_date": self.version_date,
            "source_capabilities": list(self.source_capabilities),
            "requires_services": list(self.requires_services),
            "optional_services": list(self.optional_services),
            "requires_modules": list(self.requires_modules),
            "optional_modules": list(self.optional_modules),
            "dependency_policy": self.dependency_policy,
            "dependency_wait_timeout_s": float(self.dependency_wait_timeout_s),
            "deprecated": bool(self.deprecated),
            "deprecation_note": self.deprecation_note,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ModuleManifest:
        manifest = cls(
            module_id=str(payload.get("module_id", "")),
            version=str(payload.get("version", "")),
            version_date=str(payload.get("version_date", "")),
            source_capabilities=[str(item) for item in payload.get("source_capabilities", []) or []],
            requires_services=[str(item) for item in payload.get("requires_services", []) or []],
            optional_services=[str(item) for item in payload.get("optional_services", []) or []],
            requires_modules=[str(item) for item in payload.get("requires_modules", []) or []],
            optional_modules=[str(item) for item in payload.get("optional_modules", []) or []],
            dependency_policy=str(payload.get("dependency_policy", "strict")),
            dependency_wait_timeout_s=float(payload.get("dependency_wait_timeout_s", 10.0)),
            deprecated=bool(payload.get("deprecated", False)),
            deprecation_note=str(payload.get("deprecation_note", "")),
        )
        manifest.validate()
        return manifest
