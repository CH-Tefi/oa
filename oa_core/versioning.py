"""Version constants and compatibility helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

OA_VERSION = "1.0.0"
MODULE_API_VERSION = 1


@dataclass(frozen=True)
class CompatibilityResult:
    ok: bool
    reason: str = ""


def parse_version(value: str) -> Version:
    """Parse and validate a semantic version string."""

    try:
        return Version(str(value))
    except InvalidVersion as exc:
        raise ValueError(f"invalid version: {value}") from exc


def is_compatible(requirement_spec: str, version: str) -> bool:
    """Check whether version matches a PEP 440 specifier expression."""

    spec = SpecifierSet(str(requirement_spec))
    return Version(str(version)) in spec


def _normalise_module_api_requirement(requirement: Any) -> str:
    if isinstance(requirement, int):
        return f"=={requirement}"
    raw = str(requirement).strip()
    if raw.isdigit():
        return f"=={raw}"
    return raw


def check_plugin_compatibility(metadata: dict[str, Any]) -> CompatibilityResult:
    """Validate plugin metadata against OA and Module API versions."""

    required = ["plugin_version", "requires_module_api"]
    missing = [key for key in required if key not in metadata]
    if missing:
        return CompatibilityResult(ok=False, reason=f"missing metadata keys: {missing}")

    try:
        parse_version(str(metadata.get("plugin_version")))
    except ValueError as exc:
        return CompatibilityResult(ok=False, reason=str(exc))

    try:
        oa_requirement = metadata.get("requires_oa")
        if oa_requirement is None:
            return CompatibilityResult(
                ok=False,
                reason="missing metadata keys: ['requires_oa']",
            )
        oa_spec = str(oa_requirement)
        if not is_compatible(oa_spec, OA_VERSION):
            return CompatibilityResult(
                ok=False,
                reason=(
                    "requires_oa mismatch: "
                    f"plugin requires '{oa_spec}', running OA is '{OA_VERSION}'"
                ),
            )
    except (InvalidSpecifier, InvalidVersion, ValueError) as exc:
        return CompatibilityResult(ok=False, reason=f"invalid requires_oa: {exc}")

    try:
        api_spec = _normalise_module_api_requirement(metadata.get("requires_module_api"))
        if not is_compatible(api_spec, str(MODULE_API_VERSION)):
            return CompatibilityResult(
                ok=False,
                reason=(
                    "requires_module_api mismatch: "
                    f"plugin requires '{api_spec}', running module API is '{MODULE_API_VERSION}'"
                ),
            )
    except (InvalidSpecifier, InvalidVersion, ValueError) as exc:
        return CompatibilityResult(ok=False, reason=f"invalid requires_module_api: {exc}")

    return CompatibilityResult(ok=True)
