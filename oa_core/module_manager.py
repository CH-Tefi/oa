"""Module manager with hot-load, config reload and upgrade flow."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import logging
import threading
import time
from pathlib import Path
from typing import Any

from .config_store import ConfigStore
from .deprecations import warn_deprecated
from .exceptions import ModuleConfigError, ModuleLoadError, ModuleUpgradeError, PluginCompatibilityError
from .logging_setup import parse_log_level
from .manifest import ModuleManifest
from .module_base import BaseModule
from .plugin_discovery import PluginSpec, discover_plugins
from .registry import ModuleRegistry, RegistryStore
from .runtime import OARuntime
from .store_repo import GitStore, is_newer_version
from .upgrade_context import UpgradeContext
from .utils import now_iso, now_ts
from .versioning import OA_VERSION, MODULE_API_VERSION

log = logging.getLogger("oa.manager")


class ModuleManager:
    """Runtime orchestrator for module lifecycle, hot-load and upgrades."""

    def __init__(
        self,
        *,
        registry: ModuleRegistry,
        config_dir: Path,
        state_dir: Path,
        runtime: OARuntime | None = None,
        registry_cfg: dict[str, Any] | None = None,
        store_cfg: dict[str, Any] | None = None,
        local_modules_cfg: dict[str, Any] | None = None,
        module_sources: dict[str, str] | None = None,
        module_dependencies: dict[str, Any] | None = None,
        plugin_group: str = "oa.modules",
    ) -> None:
        self.registry = registry
        self.store = ConfigStore(config_dir=config_dir, state_dir=state_dir)
        self._modules: dict[str, BaseModule] = {}
        self._module_meta: dict[str, dict[str, Any]] = {}
        self._module_manifests: dict[str, ModuleManifest] = {}
        self._dependency_runtime_status: dict[str, dict[str, Any]] = {}
        self._state_schema_versions: dict[str, int] = {}
        self._lock = threading.RLock()
        self.runtime = runtime or OARuntime({"event_bus": {"enabled": False}, "services": {"async_call": False}})
        self.runtime.set_manager(self)
        self._plugin_group = plugin_group
        self._plugins: dict[str, PluginSpec] = discover_plugins(group=self._plugin_group)
        local_cfg = local_modules_cfg if local_modules_cfg is not None else {"enabled": True, "package": "modules"}
        self._local_modules_enabled = bool(dict(local_cfg).get("enabled", False))
        self._local_modules_package = str(dict(local_cfg).get("package", "modules_local")).strip() or "modules_local"
        self._module_sources = {
            str(module_id): str(source).strip().lower()
            for module_id, source in dict(module_sources or {}).items()
        }
        self._module_dependencies = self._normalize_dependencies(module_dependencies or {})

        registry_cfg = dict(registry_cfg or {})
        registry_enabled = bool(registry_cfg.get("enabled", True))
        registry_path = Path(registry_cfg.get("path", str(state_dir / "registry.json")))
        if not registry_path.is_absolute():
            registry_path = state_dir.parent / registry_path
        self.registry_store = RegistryStore(
            registry_path,
            enabled=registry_enabled,
            persist_interval_seconds=float(registry_cfg.get("persist_interval_seconds", 5.0)),
        )
        self._store_cfg = dict(store_cfg or {})
        cache_dir_value = self._store_cfg.get("cache_dir", str(registry_path.parent / "store_cache"))
        cache_dir = Path(str(cache_dir_value))
        if not cache_dir.is_absolute():
            cache_dir = state_dir.parent / cache_dir
        repo_url = str(self._store_cfg.get("repo_url", "") or "").strip()
        self._git_store: GitStore | None = None
        if repo_url:
            self._git_store = GitStore(
                repo_url=repo_url,
                branch=str(self._store_cfg.get("branch", "main")),
                cache_dir=cache_dir,
                refresh_ttl_s=int(self._store_cfg.get("refresh_ttl_s", 300)),
                install_mode=str(self._store_cfg.get("install_mode", "wheel")),
                trust=str(self._store_cfg.get("trust", "pinned")),
            )
        self._allow_systemd_restart = bool(self._store_cfg.get("allow_systemd_restart", False))

    def get_loaded_module(self, module_id: str) -> BaseModule | None:
        with self._lock:
            return self._modules.get(module_id)

    def load_module(self, module_id: str, hot_reload: bool = False) -> BaseModule:
        with self._lock:
            config_file = self._config_file_for(module_id)
            config = self.store.load_module_config(config_file)
            source, plugin_spec = self._resolve_source(module_id, refresh_plugins=hot_reload)
            self._module_meta[module_id] = self._source_info(module_id, source, plugin_spec)

            try:
                if source == "local":
                    module = self._load_local_module(module_id, config, hot_reload=hot_reload)
                else:
                    module = self._load_plugin_module(module_id, config, plugin_spec=plugin_spec)
            except Exception as exc:
                raise ModuleLoadError(f"failed to load {module_id}: {exc}") from exc

            if not isinstance(module, BaseModule):
                raise ModuleLoadError(f"{module_id} does not inherit BaseModule")
            self._ensure_module_identity(module, module_id)

            module.set_manager(self)
            module.set_runtime(self.runtime)
            try:
                module.reload_config(config)
            except Exception as exc:
                self._record_error(module_id, exc)
                raise ModuleConfigError(f"invalid config for {module_id}: {exc}") from exc
            self._apply_module_log_level(module_id, config)

            persisted = self._load_and_migrate_state(module_id, module)
            module.import_state(persisted.get("module_state") or {})
            self._modules[module_id] = module
            self._module_meta[module_id] = self._source_info(module_id, source, plugin_spec)
            self._module_manifests[module_id] = self._merged_manifest(module_id, module)
            module.on_load()
            manifest = self._module_manifests[module_id]
            if manifest.deprecated:
                warn_deprecated(
                    f"module.{module_id}",
                    manifest.deprecation_note or f"module {module_id} is deprecated",
                    once_key=f"module-deprecated:{module_id}",
                    emit_event=lambda payload: self._emit_event(
                        "runtime.deprecated",
                        {"module_id": module_id, **payload},
                    ),
                )
            if source == "plugin":
                metadata = plugin_spec.plugin_metadata if plugin_spec is not None else {}
                self._emit_event(
                    "plugin.loaded",
                    {
                        "module_id": module_id,
                        "plugin_version": (plugin_spec.plugin_metadata or {}).get("plugin_version")
                        if plugin_spec is not None
                        else None,
                    },
                )
            self._save_state(module_id, module, old_state=persisted)
            self._update_registry_from_module(module_id, module, enabled=module.is_enabled)
            return module

    def unload_module(self, module_id: str) -> None:
        with self._lock:
            module = self._modules.get(module_id)
            if module is None:
                return
            module.stop()
            self._cleanup_module(module)
            self._save_state(module_id, module)
            self._modules.pop(module_id, None)
            self.registry_store.update_module(
                module_id,
                enabled=False,
                running=False,
                last_stop_ts=now_ts(),
                last_error=module.status().get("last_error") or None,
            )
            self._emit_event("module.stopped", {"module_id": module_id})
            self._emit_event("module.disabled", {"module_id": module_id})

    def enable_module(self, module_id: str) -> dict[str, Any]:
        with self._lock:
            return self._enable_module_internal(module_id, chain=[])

    def _enable_module_internal(self, module_id: str, *, chain: list[str]) -> dict[str, Any]:
        if module_id in chain:
            cycle = " -> ".join(chain + [module_id])
            raise ModuleLoadError(f"dependency cycle detected: {cycle}")
        module = self._modules.get(module_id) or self.load_module(module_id)
        deps = self._dependency_info(module_id, module=module)
        policy = str(deps.get("policy_applied", "strict"))
        next_chain = chain + [module_id]
        modules_required_missing: list[str] = []
        modules_optional_missing: list[str] = []
        services_required_missing: list[str] = []
        services_optional_missing: list[str] = []
        waited_s = 0.0

        # Module-dependencies influence start order and enable cascade.
        for required_id in deps["requires_modules"]:
            if not self._is_known_module(required_id):
                modules_required_missing.append(required_id)
                continue
            required_module = self._modules.get(required_id)
            if required_module is None or not bool(required_module.status()["running"]):
                self._enable_module_internal(required_id, chain=next_chain)

        for optional_id in deps["optional_modules"]:
            if not self._is_known_module(optional_id):
                modules_optional_missing.append(optional_id)
                log.warning(
                    "optional dependency %s for module %s is unknown; continuing",
                    optional_id,
                    module_id,
                )
                continue
            optional_module = self._modules.get(optional_id)
            if optional_module is not None and bool(optional_module.status()["running"]):
                continue
            try:
                self._enable_module_internal(optional_id, chain=next_chain)
            except Exception as exc:
                modules_optional_missing.append(optional_id)
                log.warning(
                    "optional dependency %s for module %s failed to enable: %s",
                    optional_id,
                    module_id,
                    exc,
                )

        # Service-dependencies do not affect topo-order directly.
        required_services = list(deps["requires_services"])
        optional_services = list(deps["optional_services"])
        start_wait = time.time()
        timeout_s = float(deps.get("dependency_wait_timeout_s", 0.0))
        while True:
            available = self._available_services()
            services_required_missing = [name for name in required_services if name not in available]
            if not services_required_missing:
                break
            if timeout_s <= 0:
                break
            elapsed = time.time() - start_wait
            if elapsed >= timeout_s:
                break
            time.sleep(0.1)
        waited_s = max(0.0, time.time() - start_wait)
        available = self._available_services()
        services_required_missing = [name for name in required_services if name not in available]
        services_optional_missing = [name for name in optional_services if name not in available]

        if modules_required_missing:
            if policy == "strict":
                raise ModuleLoadError(
                    f"module {module_id} missing required modules: {modules_required_missing}"
                )
        if services_required_missing:
            if policy == "strict":
                raise ModuleLoadError(
                    f"module {module_id} missing required services: {services_required_missing}"
                )

        dependency_status = {
            "modules": {
                "required": list(deps["requires_modules"]),
                "optional": list(deps["optional_modules"]),
                "required_missing": sorted(set(modules_required_missing)),
                "optional_missing": sorted(set(modules_optional_missing)),
            },
            "services": {
                "required": list(required_services),
                "optional": list(optional_services),
                "required_missing": sorted(set(services_required_missing)),
                "optional_missing": sorted(set(services_optional_missing)),
            },
            "policy_applied": policy,
            "waited_s": round(waited_s, 3),
        }
        self._dependency_runtime_status[module_id] = dependency_status

        try:
            module.start()
            self._save_state(module_id, module)
            self._update_registry_from_module(
                module_id,
                module,
                enabled=True,
                running=True,
                last_start_ts=now_ts(),
            )
            self._emit_event("module.enabled", {"module_id": module_id})
            self._emit_event("module.started", {"module_id": module_id})
            payload = module.status()
            payload = self._with_source_details(module_id, payload)
            return payload
        except PluginCompatibilityError as exc:
            self.registry_store.update_module(
                module_id,
                enabled=True,
                running=False,
                last_error=str(exc),
                last_error_ts=now_ts(),
            )
            self._emit_event("plugin.incompatible", {"module_id": module_id, "reason": str(exc)})
            raise
        except Exception as exc:
            self._record_error(module_id, exc)
            raise

    def disable_module(self, module_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                module = self._modules.get(module_id) or self.load_module(module_id)
                module.stop()
                self._save_state(module_id, module)
                self._update_registry_from_module(
                    module_id,
                    module,
                    enabled=False,
                    running=False,
                    last_stop_ts=now_ts(),
                )
                self._emit_event("module.stopped", {"module_id": module_id})
                self._emit_event("module.disabled", {"module_id": module_id})
                payload = module.status()
                payload = self._with_source_details(module_id, payload)
                return payload
            except Exception as exc:
                self._record_error(module_id, exc)
                raise

    def reload_config(self, module_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                module = self._modules.get(module_id) or self.load_module(module_id)
                config_file = self._config_file_for(module_id)
                config = self.store.load_module_config(config_file)
                validated = module.load_config(config)
                old_cfg = module.get_config()
                diff = module.diff_config(old_cfg, validated)
                requires_restart = bool(diff.get("requires_restart", False))
                reason = str(diff.get("reason", "n/a"))
                changed_keys = list(diff.get("changed_keys", []))

                was_running = bool(module.status()["running"])
                if requires_restart and was_running:
                    module.stop()
                    self._emit_event("module.stopped", {"module_id": module_id})
                    module.reload_config(validated)
                    module.start()
                    self._emit_event("module.started", {"module_id": module_id})
                    log.info(
                        "module %s config reloaded with restart (reason=%s changed=%s)",
                        module_id,
                        reason,
                        changed_keys,
                    )
                    self._update_registry_from_module(
                        module_id,
                        module,
                        enabled=True,
                        running=True,
                        last_stop_ts=now_ts(),
                        last_start_ts=now_ts(),
                    )
                else:
                    module.reload_config(validated)
                    if requires_restart:
                        log.info(
                            "module %s config requires restart but module is stopped (reason=%s changed=%s)",
                            module_id,
                            reason,
                            changed_keys,
                        )
                    else:
                        log.info(
                            "module %s config reloaded live (reason=%s changed=%s)",
                            module_id,
                            reason,
                            changed_keys,
                        )

                self._emit_event(
                    "module.config_reloaded",
                    {
                        "module_id": module_id,
                        "requires_restart": requires_restart,
                        "changed_keys": changed_keys,
                        "reason": reason,
                    },
                )
                self._apply_module_log_level(module_id, config)
                self._save_state(module_id, module)
                self._update_registry_from_module(module_id, module)
                payload = module.status()
                payload = self._with_source_details(module_id, payload)
                payload["config_reload"] = {
                    "requires_restart": requires_restart,
                    "changed_keys": changed_keys,
                    "reason": reason,
                }
                return payload
            except Exception as exc:
                self._record_error(module_id, exc)
                raise

    def hot_reload_module(self, module_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                previous = self._modules.get(module_id) or self.load_module(module_id)
                was_running = bool(previous.status()["running"])
                previous.stop()
                if was_running:
                    self._emit_event("module.stopped", {"module_id": module_id})
                self._cleanup_module(previous)
                self._save_state(module_id, previous)

                module = self.load_module(module_id, hot_reload=True)
                if was_running:
                    module.start()
                    self._emit_event("module.started", {"module_id": module_id})
                self._save_state(module_id, module)
                self._update_registry_from_module(
                    module_id,
                    module,
                    enabled=module.is_enabled,
                    running=bool(module.status()["running"]),
                    last_start_ts=now_ts() if was_running else None,
                )
                self._emit_event("module.hot_reloaded", {"module_id": module_id})
                payload = module.status()
                return self._with_source_details(module_id, payload)
            except Exception as exc:
                self._record_error(module_id, exc)
                raise

    def upgrade_module(self, module_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                current = self._modules.get(module_id) or self.load_module(module_id)
                was_running = bool(current.status()["running"])
                old_state = self._load_and_migrate_state(module_id, current)

                current.stop()
                if was_running:
                    self._emit_event("module.stopped", {"module_id": module_id})
                self._save_state(module_id, current, old_state=old_state)

                candidate = self.load_module(module_id, hot_reload=True)
                from_version = str(old_state.get("installed_version") or "0.0.0")
                to_version = str(candidate.version)
                did_upgrade = False
                try:
                    if candidate.needs_upgrade(from_version, to_version):
                        cfg = self.store.load_module_config(self._config_file_for(module_id))
                        context = UpgradeContext(
                            module_id=module_id,
                            state_path=self.store.state_path(module_id),
                            old_state=old_state,
                            new_config=cfg,
                            shared={"manager": self, "runtime": self.runtime},
                        )
                        candidate.upgrade(from_version, to_version, context)
                        did_upgrade = True
                except Exception as exc:
                    raise ModuleUpgradeError(f"upgrade failed for {module_id}: {exc}") from exc

                if was_running:
                    candidate.start()
                    self._emit_event("module.started", {"module_id": module_id})

                self._save_state(module_id, candidate, old_state=old_state, upgraded=did_upgrade)
                self._update_registry_from_module(
                    module_id,
                    candidate,
                    enabled=candidate.is_enabled,
                    running=bool(candidate.status()["running"]),
                    last_start_ts=now_ts() if was_running else None,
                )
                if did_upgrade:
                    self._emit_event(
                        "module.upgraded",
                        {"module_id": module_id, "from_version": from_version, "to_version": to_version},
                    )
                payload = candidate.status()
                return self._with_source_details(module_id, payload)
            except Exception as exc:
                self._record_error(module_id, exc)
                raise

    def list_modules(
        self,
        include_diagnostics: bool = False,
        include_registry: bool = False,
        include_source: bool = False,
    ) -> list[Any]:
        with self._lock:
            module_ids = self._known_module_ids()
            if not include_diagnostics and not include_registry and not include_source:
                return module_ids

            out: list[dict[str, Any]] = []
            for module_id in module_ids:
                entry: dict[str, Any] = {"module_id": module_id}
                if include_source:
                    entry["source"] = self._module_source_info(module_id)
                    entry["manifest"] = self._manifest_for(module_id).to_dict()
                    deps = self._dependency_runtime_status.get(module_id)
                    if deps is None:
                        base = self._dependency_info(module_id)
                        deps = {
                            "modules": {
                                "required": list(base["requires_modules"]),
                                "optional": list(base["optional_modules"]),
                                "required_missing": [],
                                "optional_missing": [],
                            },
                            "services": {
                                "required": list(base["requires_services"]),
                                "optional": list(base["optional_services"]),
                                "required_missing": [],
                                "optional_missing": [],
                            },
                            "policy_applied": base["policy_applied"],
                            "waited_s": 0.0,
                        }
                    entry["dependencies"] = deps
                if include_registry:
                    entry["registry"] = self.registry_store.get_module(module_id)
                if include_diagnostics:
                    try:
                        module = self._modules.get(module_id) or self.load_module(module_id)
                        entry["status"] = module.status()
                        entry["diagnostics"] = module.diagnostics()
                    except Exception as exc:
                        entry["error"] = str(exc)
                out.append(entry)
            return out

    def status(
        self,
        module_id: str | None = None,
        *,
        include_diagnostics: bool = True,
        include_registry: bool = False,
    ) -> dict[str, Any]:
        with self._lock:
            if module_id is not None:
                module = self._modules.get(module_id) or self.load_module(module_id)
                payload = module.status()
                payload = self._with_source_details(module_id, payload)
                self._update_registry_from_module(module_id, module)
                if include_diagnostics:
                    payload["diagnostics"] = module.diagnostics()
                if include_registry:
                    payload["registry"] = self.registry_store.get_module(module_id)
                return payload

            data: dict[str, Any] = {}
            for current_id in self._known_module_ids():
                try:
                    module = self._modules.get(current_id) or self.load_module(current_id)
                    payload = module.status()
                    payload = self._with_source_details(current_id, payload)
                    self._update_registry_from_module(current_id, module)
                    if include_diagnostics:
                        payload["diagnostics"] = module.diagnostics()
                    if include_registry:
                        payload["registry"] = self.registry_store.get_module(current_id)
                    data[current_id] = payload
                except Exception as exc:  # defensive isolation
                    self._record_error(current_id, exc)
                    source_info = self._module_source_info(current_id)
                    data[current_id] = {
                        "module_id": current_id,
                        "enabled": False,
                        "running": False,
                        "version": "unknown",
                        "version_date": "unknown",
                        "last_error": str(exc),
                        "uptime": 0.0,
                        "state_schema_version": self._state_schema_versions.get(
                            current_id, self.store.default_state_schema_version
                        ),
                        "source": source_info,
                        "compatibility": dict(source_info.get("compatibility") or {"ok": False, "reason": str(exc)}),
                    }
            return data

    def start_enabled(self, module_ids: list[str]) -> None:
        with self._lock:
            start_order = self._resolve_start_order(module_ids)
            for module_id in start_order:
                try:
                    self._enable_module_internal(module_id, chain=[])
                except Exception as exc:
                    self._record_error(module_id, exc)
                    log.exception("failed to enable module %s", module_id)

    def restore_enabled_modules(self) -> list[str]:
        with self._lock:
            enabled_ids = self.registry_store.enabled_modules()
        started: list[str] = []
        for module_id in enabled_ids:
            try:
                self.enable_module(module_id)
                started.append(module_id)
            except Exception as exc:
                self._record_error(module_id, exc)
                log.exception("failed to restore module %s", module_id)
        return started

    def stop_all(self) -> None:
        with self._lock:
            for module_id, module in list(self._modules.items()):
                try:
                    module.stop()
                    self._cleanup_module(module)
                    self._update_registry_from_module(
                        module_id,
                        module,
                        enabled=False,
                        running=False,
                        last_stop_ts=now_ts(),
                    )
                    self._emit_event("module.stopped", {"module_id": module_id})
                    self._emit_event("module.disabled", {"module_id": module_id})
                except Exception as exc:
                    self._record_error(module_id, exc)
                    log.exception("failed to stop module %s", module_id)
                finally:
                    self._save_state(module_id, module)
            self.registry_store.flush()

    def _save_state(
        self,
        module_id: str,
        module: BaseModule,
        old_state: dict[str, Any] | None = None,
        upgraded: bool = False,
    ) -> None:
        previous = old_state or self.store.load_module_state(module_id)
        exported_state = module.export_state() or {}
        if not exported_state and isinstance(previous.get("module_state"), dict):
            exported_state = dict(previous.get("module_state") or {})
        payload = {
            "state_schema_version": int(self._state_schema_versions.get(module_id, self.store.default_state_schema_version)),
            "installed_version": str(module.version),
            "installed_date": str(module.version_date),
            "last_upgrade_ts": float(previous.get("last_upgrade_ts") or 0.0),
            "module_state": exported_state,
        }
        if upgraded:
            payload["last_upgrade_ts"] = now_ts()
        self.store.save_module_state(module_id, payload)

    def _apply_module_log_level(self, module_id: str, config: dict[str, Any]) -> None:
        default_level = logging.getLogger("oa").getEffectiveLevel() or logging.INFO
        level = parse_log_level(config.get("log_level"), default_level)
        logger = logging.getLogger(f"oa.module.{module_id}")
        logger.setLevel(level)

    def _cleanup_module(self, module: BaseModule) -> None:
        try:
            module.on_unload()
        except Exception:
            log.exception("module on_unload failed: %s", module.module_id)

    def _update_registry_from_module(
        self,
        module_id: str,
        module: BaseModule,
        *,
        enabled: bool | None = None,
        running: bool | None = None,
        last_start_ts: float | None = None,
        last_stop_ts: float | None = None,
    ) -> None:
        status = module.status()
        updates: dict[str, Any] = {
            "enabled": bool(status["enabled"]) if enabled is None else bool(enabled),
            "running": bool(status["running"]) if running is None else bool(running),
            "installed_version": str(module.version),
            "installed_date": str(module.version_date),
            "last_error": status.get("last_error") or None,
        }
        if last_start_ts is not None:
            updates["last_start_ts"] = float(last_start_ts)
        if last_stop_ts is not None:
            updates["last_stop_ts"] = float(last_stop_ts)
        if updates.get("last_error"):
            updates["last_error_ts"] = now_ts()
        self.registry_store.update_module(module_id, **updates)

    def _record_error(self, module_id: str, exc: Exception) -> None:
        self.registry_store.update_module(
            module_id,
            last_error=str(exc),
            last_error_ts=now_ts(),
        )
        self._emit_event("module.error", {"module_id": module_id, "error": str(exc)})

    def _emit_event(self, event_type: str, data: dict[str, Any]) -> None:
        try:
            self.runtime.event_bus.publish(event_type, data, source="manager")
        except Exception:
            log.exception("failed to publish event %s", event_type)

    def _refresh_plugins(self) -> None:
        self._plugins = discover_plugins(group=self._plugin_group)

    def _resolve_source(self, module_id: str, *, refresh_plugins: bool = False) -> tuple[str, PluginSpec | None]:
        configured = str(self._module_sources.get(module_id, "auto") or "auto").strip().lower()
        if configured not in {"auto", "local", "plugin"}:
            raise ModuleLoadError(f"invalid source for {module_id}: {configured}")

        local_exists = self._local_modules_enabled and self._local_module_exists(module_id)
        if refresh_plugins or configured in {"auto", "plugin"}:
            self._refresh_plugins()
        plugin_spec = self._plugins.get(module_id)

        if configured == "local":
            if not self._local_modules_enabled:
                raise ModuleLoadError("local module source is disabled")
            if not local_exists:
                raise ModuleLoadError(f"local module not found: {self._local_modules_package}.{module_id}")
            return "local", None
        if configured == "plugin":
            if plugin_spec is None:
                raise ModuleLoadError(f"plugin entry point not found for module_id={module_id}")
            return "plugin", plugin_spec

        if local_exists:
            return "local", plugin_spec
        if plugin_spec is not None:
            return "plugin", plugin_spec
        raise ModuleLoadError(f"no module source found for {module_id} (local and plugin missing)")

    def _local_module_exists(self, module_id: str) -> bool:
        try:
            return importlib.util.find_spec(f"{self._local_modules_package}.{module_id}") is not None
        except Exception:
            return False

    def _load_local_module(self, module_id: str, config: dict[str, Any], *, hot_reload: bool) -> BaseModule:
        if hot_reload:
            importlib.invalidate_caches()
        module_obj = importlib.import_module(f"{self._local_modules_package}.{module_id}")
        if hot_reload:
            module_obj = importlib.reload(module_obj)
        module_cls = self._resolve_local_module_class(module_id, module_obj)
        instance = self._instantiate_target(module_cls, module_id=module_id, config=config)
        if inspect.isclass(instance) and issubclass(instance, BaseModule):
            instance = self._instantiate_target(instance, module_id=module_id, config=config)
        if not isinstance(instance, BaseModule):
            raise ModuleLoadError(f"local module {module_id} did not create BaseModule instance")
        return instance

    def _resolve_local_module_class(self, module_id: str, module_obj: Any) -> type[Any]:
        class_name: str | None = None
        try:
            class_name = self.registry.get(module_id).class_name
        except Exception:
            class_name = None

        if class_name and hasattr(module_obj, class_name):
            return getattr(module_obj, class_name)

        candidates: list[type[Any]] = []
        for _, cls in inspect.getmembers(module_obj, inspect.isclass):
            if cls is BaseModule:
                continue
            if not issubclass(cls, BaseModule):
                continue
            if cls.__module__ != module_obj.__name__:
                continue
            candidates.append(cls)

        if not candidates:
            raise ModuleLoadError(f"no BaseModule subclass found in {self._local_modules_package}.{module_id}")
        if len(candidates) == 1:
            return candidates[0]

        id_matches = [cls for cls in candidates if str(getattr(cls, "module_id", "")) == module_id]
        if len(id_matches) == 1:
            return id_matches[0]
        raise ModuleLoadError(
            f"multiple BaseModule subclasses in {self._local_modules_package}.{module_id}; "
            f"set registry class_name or keep one class"
        )

    def _load_plugin_module(self, module_id: str, config: dict[str, Any], *, plugin_spec: PluginSpec | None) -> BaseModule:
        if plugin_spec is None:
            raise ModuleLoadError(f"plugin entry point not found for module_id={module_id}")
        if not plugin_spec.compatibility.ok:
            metadata = plugin_spec.plugin_metadata or {}
            reason = plugin_spec.compatibility.reason or "incompatible plugin"
            self._emit_event(
                "plugin.incompatible",
                {
                    "module_id": module_id,
                    "reason": reason,
                    "plugin_version": metadata.get("plugin_version"),
                    "requires_oa": metadata.get("requires_oa"),
                    "requires_module_api": metadata.get("requires_module_api"),
                },
            )
            raise PluginCompatibilityError(
                f"plugin '{module_id}' incompatible: {reason}; "
                f"oa={OA_VERSION}, module_api={MODULE_API_VERSION}"
            )
        target = plugin_spec.load()
        instance = self._instantiate_target(target, module_id=module_id, config=config)
        if inspect.isclass(instance) and issubclass(instance, BaseModule):
            instance = self._instantiate_target(instance, module_id=module_id, config=config)
        if not isinstance(instance, BaseModule):
            raise ModuleLoadError(f"plugin {module_id} did not create BaseModule instance")
        return instance

    def _instantiate_target(self, target: Any, *, module_id: str, config: dict[str, Any]) -> Any:
        if not callable(target):
            return target

        attempts = [
            {"module_id": module_id, "runtime": self.runtime, "config": config},
            {"runtime": self.runtime, "config": config},
            {"module_id": module_id, "runtime": self.runtime},
            {"runtime": self.runtime},
            {"config": config},
            {},
        ]
        first_error: Exception | None = None
        for kwargs in attempts:
            try:
                return self._call_with_supported_kwargs(target, kwargs)
            except TypeError as exc:
                if first_error is None:
                    first_error = exc
                continue
        if first_error is not None:
            raise first_error
        return target()

    def _call_with_supported_kwargs(self, target: Any, values: dict[str, Any]) -> Any:
        signature = inspect.signature(target)
        kwargs: dict[str, Any] = {}
        params = signature.parameters

        has_var_kw = any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values())
        if has_var_kw:
            kwargs = dict(values)
        else:
            kwargs = {
                name: value
                for name, value in values.items()
                if name in params and params[name].kind != inspect.Parameter.POSITIONAL_ONLY
            }

        for param in params.values():
            if param.kind in (inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL):
                continue
            if param.kind == inspect.Parameter.POSITIONAL_ONLY and param.default is inspect.Parameter.empty:
                raise TypeError(f"unsupported positional-only parameter: {param.name}")
            if param.default is inspect.Parameter.empty and param.name not in kwargs:
                raise TypeError(f"missing required argument: {param.name}")

        return target(**kwargs)

    def _ensure_module_identity(self, module: BaseModule, requested_id: str) -> None:
        current_id = str(getattr(module, "module_id", "") or "").strip()
        if current_id in {"", "base"}:
            module.module_id = requested_id
            return
        if current_id != requested_id:
            raise ModuleLoadError(
                f"module_id mismatch: requested={requested_id} plugin/local returned={current_id}"
            )

    def _config_file_for(self, module_id: str) -> str:
        try:
            return self.registry.get(module_id).config_file
        except Exception:
            return f"{module_id}.json"

    def _known_module_ids(self) -> list[str]:
        self._refresh_plugins()
        module_ids = set(self.registry.list_ids())
        module_ids.update(self._modules.keys())
        module_ids.update(self._module_sources.keys())
        module_ids.update(self._module_dependencies.keys())
        for dep_cfg in self._module_dependencies.values():
            module_ids.update(dep_cfg.get("requires_modules", []))
            module_ids.update(dep_cfg.get("optional_modules", []))
        module_ids.update(self._plugins.keys())
        snapshot = self.registry_store.snapshot()
        module_ids.update((snapshot.get("modules") or {}).keys())
        return sorted(module_ids)

    def _source_info(self, module_id: str, source: str, plugin_spec: PluginSpec | None) -> dict[str, Any]:
        info: dict[str, Any] = {"type": source}
        if source == "plugin" and plugin_spec is not None:
            metadata = plugin_spec.plugin_metadata or {}
            info["entry_point"] = plugin_spec.import_path
            info["distribution"] = plugin_spec.distribution_name
            info["distribution_version"] = plugin_spec.distribution_version
            info["plugin_id"] = metadata.get("plugin_id", module_id)
            info["plugin_version"] = metadata.get("plugin_version")
            info["requires_oa"] = metadata.get("requires_oa")
            info["requires_module_api"] = metadata.get("requires_module_api")
            info["capabilities"] = list(metadata.get("capabilities", []))
            info["group"] = plugin_spec.group
            info["deprecations"] = list(plugin_spec.deprecations)
            info["compatibility"] = {
                "ok": bool(plugin_spec.compatibility.ok),
                "reason": plugin_spec.compatibility.reason,
            }
        return info

    def _module_source_info(self, module_id: str) -> dict[str, Any]:
        meta = self._module_meta.get(module_id)
        if meta is not None:
            return dict(meta)
        try:
            source, plugin_spec = self._resolve_source(module_id, refresh_plugins=False)
            info = self._source_info(module_id, source, plugin_spec)
        except Exception as exc:
            info = {
                "type": "unresolved",
                "compatibility": {"ok": False, "reason": str(exc)},
            }
        self._module_meta[module_id] = info
        return dict(info)

    def _with_source_details(self, module_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        source = self._module_source_info(module_id)
        payload["source"] = source
        payload["state_schema_version"] = int(
            self._state_schema_versions.get(module_id, self.store.default_state_schema_version)
        )
        manifest = self._manifest_for(module_id)
        payload["manifest"] = manifest.to_dict()
        deps = self._dependency_runtime_status.get(module_id)
        if deps is None:
            base = self._dependency_info(module_id)
            deps = {
                "modules": {
                    "required": list(base["requires_modules"]),
                    "optional": list(base["optional_modules"]),
                    "required_missing": [],
                    "optional_missing": [],
                },
                "services": {
                    "required": list(base["requires_services"]),
                    "optional": list(base["optional_services"]),
                    "required_missing": [],
                    "optional_missing": [],
                },
                "policy_applied": base["policy_applied"],
                "waited_s": 0.0,
            }
        payload["dependencies"] = deps
        if source.get("type") == "plugin":
            payload["plugin_version"] = source.get("plugin_version")
            payload["requires_oa"] = source.get("requires_oa")
            payload["requires_module_api"] = source.get("requires_module_api")
            payload["compatibility"] = dict(source.get("compatibility") or {"ok": True, "reason": ""})
        return payload

    def _load_and_migrate_state(self, module_id: str, module: BaseModule) -> dict[str, Any]:
        raw = self.store.read_raw_module_state(module_id)
        state = dict(raw)
        from_version = int(state.get("state_schema_version", 0))
        to_version = int(self.store.default_state_schema_version)
        migrated = False

        if from_version != to_version:
            try:
                migrated_state = module.migrate_state_schema(from_version, to_version, dict(state))
            except (NotImplementedError, ValueError):
                if from_version == 0 and "state_schema_version" not in raw:
                    state["state_schema_version"] = to_version
                    migrated = True
                else:
                    raise
            else:
                if not isinstance(migrated_state, dict):
                    raise ModuleLoadError(
                        f"state schema migration for {module_id} returned non-dict payload"
                    )
                state = dict(migrated_state)
                state["state_schema_version"] = to_version
                migrated = True

        state.setdefault("state_schema_version", to_version)
        state.setdefault("installed_version", "0.0.0")
        state.setdefault("installed_date", "1970-01-01")
        state.setdefault("last_upgrade_ts", 0.0)
        state.setdefault("module_state", {})
        if not isinstance(state.get("module_state"), dict):
            state["module_state"] = {}

        if migrated:
            self.store.save_module_state(module_id, state)
        self._state_schema_versions[module_id] = int(state.get("state_schema_version", to_version))
        return state

    def _normalize_dependencies(self, raw: dict[str, Any]) -> dict[str, dict[str, list[str]]]:
        out: dict[str, dict[str, list[str]]] = {}
        for module_id, value in raw.items():
            key = str(module_id).strip()
            if key == "":
                continue
            requires: list[str] = []
            optional: list[str] = []
            if isinstance(value, dict):
                requires = self._normalize_module_id_list(value.get("requires"))
                optional = self._normalize_module_id_list(value.get("optional"))
            elif isinstance(value, list):
                requires = self._normalize_module_id_list(value)
            else:
                log.warning("invalid dependency config for %s: %r", key, value)
                continue
            requires = [item for item in requires if item != key]
            optional = [item for item in optional if item != key and item not in requires]
            out[key] = {"requires_modules": requires, "optional_modules": optional}
        return out

    def _normalize_module_id_list(self, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            if not isinstance(item, str):
                continue
            module_id = item.strip()
            if module_id == "" or module_id in seen:
                continue
            seen.add(module_id)
            out.append(module_id)
        return out

    def _dependency_info(
        self,
        module_id: str,
        *,
        module: BaseModule | None = None,
    ) -> dict[str, Any]:
        manifest = self._manifest_for(module_id, module=module)
        cfg = self._module_dependencies.get(module_id) or {"requires_modules": [], "optional_modules": []}
        requires_modules = sorted(
            set(list(manifest.requires_modules) + list(cfg.get("requires_modules", [])))
            - {module_id}
        )
        optional_modules = sorted(
            set(list(manifest.optional_modules) + list(cfg.get("optional_modules", [])))
            - set(requires_modules)
            - {module_id}
        )
        return {
            "requires_modules": requires_modules,
            "optional_modules": optional_modules,
            "requires_services": sorted(set(list(manifest.requires_services))),
            "optional_services": sorted(set(list(manifest.optional_services))),
            "policy_applied": manifest.dependency_policy,
            "dependency_wait_timeout_s": float(manifest.dependency_wait_timeout_s),
        }

    def _is_known_module(self, module_id: str) -> bool:
        if module_id in self._modules:
            return True
        if module_id in self.registry.list_ids():
            return True
        if module_id in self._module_sources:
            return True
        if module_id in self._plugins:
            return True
        if self._local_module_exists(module_id):
            return True
        self._refresh_plugins()
        return module_id in self._plugins

    def _resolve_start_order(self, module_ids: list[str]) -> list[str]:
        requested = [module_id for module_id in module_ids if isinstance(module_id, str) and module_id.strip() != ""]
        order: list[str] = []
        visited: dict[str, str] = {}

        def visit(module_id: str, stack: list[str]) -> None:
            state = visited.get(module_id)
            if state == "done":
                return
            if state == "visiting":
                cycle = " -> ".join(stack + [module_id])
                raise ModuleLoadError(f"dependency cycle detected: {cycle}")
            visited[module_id] = "visiting"
            deps = self._dependency_info(module_id)
            for required_id in deps["requires_modules"]:
                if not self._is_known_module(required_id):
                    raise ModuleLoadError(
                        f"module {module_id} requires {required_id}, but dependency is unknown"
                    )
                visit(required_id, stack + [module_id])
            visited[module_id] = "done"
            if module_id not in order:
                order.append(module_id)

        for module_id in requested:
            visit(module_id, [])
        return order

    def _manifest_for(self, module_id: str, *, module: BaseModule | None = None) -> ModuleManifest:
        if module_id in self._module_manifests and module is None:
            return self._module_manifests[module_id]
        if module is not None:
            merged = self._merged_manifest(module_id, module)
            self._module_manifests[module_id] = merged
            return merged
        return ModuleManifest(
            module_id=module_id,
            version="unknown",
            version_date="unknown",
        )

    def _merged_manifest(self, module_id: str, module: BaseModule) -> ModuleManifest:
        manifest = module.get_manifest()
        cfg = self._module_dependencies.get(module_id) or {"requires_modules": [], "optional_modules": []}
        merged = ModuleManifest(
            module_id=manifest.module_id,
            version=manifest.version,
            version_date=manifest.version_date,
            source_capabilities=list(manifest.source_capabilities),
            requires_services=list(manifest.requires_services),
            optional_services=list(manifest.optional_services),
            requires_modules=sorted(
                set(list(manifest.requires_modules) + list(cfg.get("requires_modules", []))) - {module_id}
            ),
            optional_modules=sorted(
                set(list(manifest.optional_modules) + list(cfg.get("optional_modules", [])))
                - set(list(manifest.requires_modules) + list(cfg.get("requires_modules", [])))
                - {module_id}
            ),
            dependency_policy=manifest.dependency_policy,
            dependency_wait_timeout_s=manifest.dependency_wait_timeout_s,
            deprecated=manifest.deprecated,
            deprecation_note=manifest.deprecation_note,
        )
        merged.validate()
        return merged

    def _available_services(self) -> set[str]:
        try:
            return {str(item["name"]) for item in self.runtime.services.list()}
        except Exception:
            return set()

    def _require_git_store(self) -> GitStore:
        if self._git_store is None:
            raise RuntimeError("store is not configured: set store.repo_url in oa.json")
        return self._git_store

    def _is_installed(self, module_id: str) -> bool:
        entry = self.registry_store.get_module(module_id) or {}
        return bool(entry.get("installed", False))

    def store_list(self, *, refresh: bool = False) -> dict[str, Any]:
        store = self._require_git_store()
        return store.list_modules(refresh=refresh)

    def installed_list(self) -> dict[str, Any]:
        modules = []
        snapshot = self.registry_store.snapshot()
        for module_id, payload in sorted((snapshot.get("modules") or {}).items(), key=lambda item: item[0]):
            if not bool((payload or {}).get("installed", False)):
                continue
            installed_version = str((payload or {}).get("installed_version") or "0.0.0")
            if installed_version in {"", "0.0.0"}:
                continue
            modules.append(
                {
                    "id": module_id,
                    "installed_version": installed_version,
                    "enabled": bool(payload.get("enabled", False)),
                    "installed_at": payload.get("installed_at"),
                    "source_ref": payload.get("source_ref"),
                    "source_commit": payload.get("source_commit"),
                    "last_upgrade_at": payload.get("last_upgrade_at"),
                    "running": bool(payload.get("running", False)),
                    "installed": bool(payload.get("installed", False)),
                }
            )
        return {"modules": modules, "count": len(modules)}

    def core_list(self) -> dict[str, Any]:
        services_ok = True
        try:
            self.runtime.services.list()
        except Exception:
            services_ok = False
        return {
            "core": [
                {"id": "core.control_socket", "status": "ok"},
                {"id": "core.registry_store", "status": "ok" if self.registry_store.enabled else "disabled"},
                {"id": "core.logbook", "status": "ok" if self.runtime.logbook_enabled else "disabled"},
                {"id": "core.diagnostics", "status": "ok"},
                {"id": "core.config_loader", "status": "ok"},
                {"id": "core.services", "status": "ok" if services_ok else "error"},
                {"id": "core.store_client", "status": "ok" if self._git_store is not None else "disabled"},
            ],
            "count": 7,
        }

    def feature_status_summary(self) -> dict[str, Any]:
        installed = self.installed_list()
        modules = list(installed.get("modules", []))
        installed_count = len(modules)
        enabled_count = len([item for item in modules if bool(item.get("enabled", False))])
        running_count = len([item for item in modules if bool(item.get("running", False))])
        return {
            "core": self.core_list(),
            "features": {
                "installed": installed_count,
                "enabled": enabled_count,
                "running": running_count,
            },
            "feature_modules": modules,
            "message": f"feature modules: {installed_count} installed, {enabled_count} enabled, {running_count} running",
        }

    def install_module_from_store(
        self,
        module_id: str,
        *,
        ref: str | None = None,
        enable: bool = True,
    ) -> dict[str, Any]:
        store = self._require_git_store()
        module = store.install_module(module_id, ref=ref)
        previous = self.registry_store.get_module(module_id) or {}
        now = now_iso()
        updates: dict[str, Any] = {
            "installed_version": module["version"],
            "installed": True,
            "installed_date": now.split("T", 1)[0],
            "installed_at": now,
            "source_ref": module["source_ref"],
            "source_commit": module["source_commit"],
            "package_name": module["package_name"],
            "enabled": bool(enable),
            "running": False,
            "last_error": None,
        }
        if self._is_installed(module_id) and str(previous.get("installed_version") or "") != str(module["version"]):
            updates["last_upgrade_at"] = now
        self.registry_store.update_module(module_id, **updates)
        self._module_sources[module_id] = "plugin"
        if bool(enable):
            status = self.runtime.services.call("module.enable", module_id=module_id)
        else:
            status = {
                "module_id": module_id,
                "enabled": False,
                "running": False,
                "version": module["version"],
            }
        return {
            "action": "store_install",
            "module_id": module_id,
            "version": module["version"],
            "enabled": bool(enable),
            "source_ref": module["source_ref"],
            "source_commit": module["source_commit"],
            "restart_requested": bool(self._allow_systemd_restart),
            "status": status,
        }

    def remove_module_from_store(self, module_id: str) -> dict[str, Any]:
        store = self._require_git_store()
        entry = self.registry_store.get_module(module_id) or {}
        if not self._is_installed(module_id):
            raise RuntimeError(f"module is not installed: {module_id}")
        try:
            self.runtime.services.call("module.disable", module_id=module_id)
        except Exception:
            pass
        package_names = []
        package_hint = str(entry.get("package_name") or "").strip()
        if package_hint:
            package_names.append(package_hint)
        package_names.append(module_id)
        deduped = []
        seen: set[str] = set()
        for value in package_names:
            item = str(value).strip()
            if not item or item in seen:
                continue
            seen.add(item)
            deduped.append(item)
        for package_name in deduped:
            try:
                store.remove_module(package_name)
                break
            except Exception:
                continue
        self.registry_store.update_module(
            module_id,
            enabled=False,
            running=False,
            installed_version="0.0.0",
            installed=False,
            installed_at=None,
            source_ref=None,
            source_commit=None,
            package_name=None,
            last_upgrade_at=now_iso(),
        )
        with self._lock:
            self._modules.pop(module_id, None)
        return {"action": "store_remove", "module_id": module_id, "removed": True}

    def enable_installed_module(self, module_id: str) -> dict[str, Any]:
        if not self._is_installed(module_id):
            raise RuntimeError(f"module is not installed: {module_id}")
        self._module_sources[module_id] = "plugin"
        payload = self.runtime.services.call("module.enable", module_id=module_id)
        self.registry_store.update_module(module_id, enabled=True)
        return payload

    def disable_installed_module(self, module_id: str) -> dict[str, Any]:
        if not self._is_installed(module_id):
            raise RuntimeError(f"module is not installed: {module_id}")
        payload = self.runtime.services.call("module.disable", module_id=module_id)
        self.registry_store.update_module(module_id, enabled=False)
        return payload

    def _upgrade_one_module_from_store(self, module_id: str, *, ref: str | None = None) -> dict[str, Any]:
        if not self._is_installed(module_id):
            raise RuntimeError(f"module is not installed: {module_id}")
        entry = self.registry_store.get_module(module_id) or {}
        current_version = str(entry.get("installed_version") or "0.0.0")
        enabled = bool(entry.get("enabled", False))
        store = self._require_git_store()
        if ref is None:
            upgrade_result = store.upgrade_module(module_id, current_version)
            if not bool(upgrade_result.get("updated", False)):
                return upgrade_result
            install_result = dict(upgrade_result.get("install") or {})
        else:
            metadata = store.module_metadata_at_ref(module_id, ref)
            if not is_newer_version(current_version, metadata.version):
                return {
                    "module_id": module_id,
                    "updated": False,
                    "installed_version": current_version,
                    "store_version": metadata.version,
                    "source_ref": ref,
                }
            install_result = store.install_module(module_id, ref=ref)
        now = now_iso()
        self.registry_store.update_module(
            module_id,
            installed_version=install_result["version"],
            installed=True,
            installed_at=now,
            source_ref=install_result.get("source_ref"),
            source_commit=install_result.get("source_commit"),
            package_name=install_result.get("package_name"),
            last_upgrade_at=now,
            enabled=enabled,
        )
        self._module_sources[module_id] = "plugin"
        if enabled:
            if self.get_loaded_module(module_id) is not None:
                status = self.runtime.services.call("module.hot_reload", module_id=module_id)
            else:
                status = self.runtime.services.call("module.enable", module_id=module_id)
        else:
            status = {
                "module_id": module_id,
                "enabled": False,
                "running": False,
                "version": install_result["version"],
            }
        return {
            "module_id": module_id,
            "updated": True,
            "from_version": current_version,
            "to_version": install_result["version"],
            "source_ref": install_result.get("source_ref"),
            "restart_requested": bool(self._allow_systemd_restart),
            "status": status,
        }

    def upgrade_modules_from_store(self, module_id: str | None = None, *, ref: str | None = None) -> dict[str, Any]:
        if module_id is not None:
            return self._upgrade_one_module_from_store(module_id, ref=ref)
        installed = self.installed_list().get("modules", [])
        results: list[dict[str, Any]] = []
        for item in installed:
            current_id = str(item.get("id"))
            try:
                results.append(self._upgrade_one_module_from_store(current_id, ref=None))
            except Exception as exc:
                results.append({"module_id": current_id, "updated": False, "error": str(exc)})
        return {"modules": results, "count": len(results)}


class CommunicationManager(ModuleManager):
    """Control facade for modules and communication services."""

    def execute(self, action: str, module_id: str | None = None, **options: Any) -> dict[str, Any]:
        if action in {"store", "store_list"}:
            return self.store_list(refresh=bool(options.get("refresh", False)))
        if action == "store_refresh":
            return self.store_list(refresh=True)
        if action in {"installed", "installed_list"}:
            return self.installed_list()
        if action in {"store_install", "module_install", "install"}:
            if module_id is None:
                raise ValueError("module_id is required for install")
            return self.install_module_from_store(
                module_id,
                ref=options.get("ref"),
                enable=bool(options.get("enable", True)),
            )
        if action in {"store_remove", "module_remove", "remove"}:
            if module_id is None:
                raise ValueError("module_id is required for remove")
            return self.remove_module_from_store(module_id)
        if action == "module_enable":
            if module_id is None:
                raise ValueError("module_id is required for module_enable")
            return self.enable_installed_module(module_id)
        if action == "module_disable":
            if module_id is None:
                raise ValueError("module_id is required for module_disable")
            return self.disable_installed_module(module_id)
        if action in {"store_upgrade", "module_upgrade"}:
            return self.upgrade_modules_from_store(module_id=module_id, ref=options.get("ref"))
        if action == "list":
            if bool(options.get("include_core", False)):
                return self.core_list()
            return self.installed_list()
        if action == "status":
            if module_id is None:
                return self.feature_status_summary()
            return self.runtime.services.call(
                "module.status",
                module_id=module_id,
                include_diagnostics=bool(options.get("include_diagnostics", True)),
                include_registry=bool(options.get("include_registry", False)),
            )
        if action == "diagnostics":
            if module_id is not None:
                payload = self.runtime.services.call(
                    "module.status",
                    module_id=module_id,
                    include_diagnostics=True,
                    include_registry=False,
                )
                return {"modules": {module_id: payload}, "runtime": self.runtime.metrics()}
            payload = self.runtime.services.call(
                "module.status",
                module_id=None,
                include_diagnostics=True,
                include_registry=False,
            )
            return {"modules": payload, "runtime": self.runtime.metrics()}
        if action == "logbook":
            since_minutes = options.get("since_minutes")
            since_ts = options.get("since_ts")
            if since_minutes is not None and since_ts is None:
                since_ts = now_ts() - (float(since_minutes) * 60.0)
            module_filter = options.get("module_id")
            if module_filter is None and module_id is not None:
                module_filter = module_id
            entries = self.runtime.services.call(
                "logbook.tail",
                tail=int(options.get("tail", 100)),
                module_id=module_filter,
                event=options.get("event"),
                since_ts=since_ts,
            )
            return {"entries": entries}
        if module_id is None:
            raise ValueError("module_id is required for this action")
        if action == "enable":
            return self.runtime.services.call("module.enable", module_id=module_id)
        if action == "disable":
            return self.runtime.services.call("module.disable", module_id=module_id)
        if action == "reload-config":
            return self.runtime.services.call("module.reload_config", module_id=module_id)
        if action == "upgrade":
            return self.runtime.services.call("module.upgrade", module_id=module_id)
        if action == "hot-reload":
            return self.runtime.services.call("module.hot_reload", module_id=module_id)
        if action == "load":
            return self.load_module(module_id).status()
        raise ValueError(f"unsupported action: {action}")
