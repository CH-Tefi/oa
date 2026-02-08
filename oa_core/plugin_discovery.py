"""Plugin discovery via Python entry points."""

from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from importlib import metadata
from typing import Any

from .versioning import CompatibilityResult, check_plugin_compatibility

LOG = logging.getLogger("oa.plugins")


@dataclass(frozen=True)
class PluginSpec:
    """Metadata for one discovered plugin entry point."""

    module_id: str
    entry_point_name: str
    import_path: str
    loader: Any
    distribution_name: str | None = None
    distribution_version: str | None = None
    plugin_metadata: dict[str, Any] | None = None
    compatibility: CompatibilityResult = CompatibilityResult(ok=False, reason="metadata not checked")
    group: str = "oa.modules"
    deprecations: tuple[str, ...] = ()

    def load(self) -> Any:
        """Load entry point target object."""

        return self.loader.load()


@dataclass(frozen=True)
class PluginInspection:
    metadata: dict[str, Any] | None
    compatibility: CompatibilityResult
    error: str | None = None


def _select_group(entry_points_obj: Any, group: str) -> list[Any]:
    if hasattr(entry_points_obj, "select"):
        return list(entry_points_obj.select(group=group))
    if isinstance(entry_points_obj, dict):
        return list(entry_points_obj.get(group, []))
    return [ep for ep in list(entry_points_obj) if getattr(ep, "group", None) == group]


def _extract_metadata_from_module(module_obj: Any) -> dict[str, Any] | None:
    if hasattr(module_obj, "get_plugin_metadata") and callable(module_obj.get_plugin_metadata):
        raw = module_obj.get_plugin_metadata()
        if isinstance(raw, dict):
            return dict(raw)
        raise TypeError("get_plugin_metadata() must return dict")

    payload = getattr(module_obj, "PLUGIN_METADATA", None)
    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise TypeError("PLUGIN_METADATA must be dict")
    return dict(payload)


def inspect_plugin_entrypoint(entry_point: Any, module_id: str) -> PluginInspection:
    try:
        target = entry_point.load()
    except Exception as exc:
        return PluginInspection(metadata=None, compatibility=CompatibilityResult(False, str(exc)), error=str(exc))

    module_name = getattr(target, "__module__", None)
    if not module_name:
        return PluginInspection(
            metadata=None,
            compatibility=CompatibilityResult(False, "missing metadata"),
            error="unable to resolve target module for metadata",
        )

    try:
        module_obj = importlib.import_module(module_name)
    except Exception as exc:
        return PluginInspection(metadata=None, compatibility=CompatibilityResult(False, str(exc)), error=str(exc))

    try:
        metadata_payload = _extract_metadata_from_module(module_obj)
    except Exception as exc:
        return PluginInspection(metadata=None, compatibility=CompatibilityResult(False, str(exc)), error=str(exc))

    if metadata_payload is None:
        return PluginInspection(
            metadata=None,
            compatibility=CompatibilityResult(False, "missing metadata"),
            error="missing metadata",
        )

    normalized = dict(metadata_payload)
    normalized.setdefault("plugin_id", module_id)
    if not isinstance(normalized.get("capabilities", []), list):
        normalized["capabilities"] = []
    compat = check_plugin_compatibility(normalized)
    return PluginInspection(metadata=normalized, compatibility=compat, error=None if compat.ok else compat.reason)


def discover_plugins(group: str = "oa.modules") -> dict[str, PluginSpec]:
    """Discover plugins from entry points.

    Discovery is tolerant: one broken entry point does not fail the full scan.
    """

    discovered: dict[str, PluginSpec] = {}
    try:
        eps_obj = metadata.entry_points()
    except Exception as exc:
        LOG.warning("entry point discovery failed: %s", exc)
        return discovered

    def _ingest_group(current_group: str) -> None:
        for ep in _select_group(eps_obj, current_group):
            try:
                module_id = str(ep.name)
                dist = getattr(ep, "dist", None)
                dist_name = getattr(dist, "name", None) if dist is not None else None
                dist_version = getattr(dist, "version", None) if dist is not None else None
                inspection = inspect_plugin_entrypoint(ep, module_id)
                spec = PluginSpec(
                    module_id=module_id,
                    entry_point_name=module_id,
                    import_path=str(getattr(ep, "value", repr(ep))),
                    loader=ep,
                    distribution_name=str(dist_name) if dist_name else None,
                    distribution_version=str(dist_version) if dist_version else None,
                    plugin_metadata=inspection.metadata,
                    compatibility=inspection.compatibility,
                    group=current_group,
                    deprecations=(),
                )
                if module_id in discovered:
                    LOG.warning("duplicate plugin entry point for module_id=%s, keeping latest", module_id)
                discovered[module_id] = spec
                if not inspection.compatibility.ok:
                    LOG.warning("plugin %s incompatible or invalid: %s", module_id, inspection.compatibility.reason)
            except Exception as exc:
                LOG.warning("failed to register plugin entry point %r: %s", ep, exc)

    _ingest_group(group)
    return discovered
