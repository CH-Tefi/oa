# Module API

Each module inherits `oa_core.module_base.BaseModule` and must define:

- `module_id: str`
- `version: str` (SemVer, example `1.2.0`)
- `version_date: str` (`YYYY-MM-DD`)
- `is_enabled: bool` (runtime toggle)
- runtime access via `self.runtime`

Formal contract:
- `oa_core.module_contract.MODULE_CONTRACT_VERSION = 1`
- auto-checked by `tests/test_module_conformance.py`
- optional CLI report: `python3 oa.py validate-modules`
- unified metadata object: `oa_core.manifest.ModuleManifest`

## Lifecycle

- `start()`: starts module thread.
- `stop()`: clean stop via event.
- `status() -> dict`: returns enabled/running/version/date/last_error/uptime.
  - required keys include: `module_id`, `enabled`, `running`, `version`, `version_date`, `health`
  - includes `state_schema_version` in manager status output
- `on_load()`: optional hook called by manager after load.
- `on_unload()`: optional hook called by manager before unload/stop.

## Config

- `load_config(cfg: dict) -> dict`: validate + apply defaults.
- `reload_config(cfg: dict) -> None`: atomic runtime apply.
- Optional `log_level` in module config controls `oa.module.<module_id>` logger.
- `diff_config(old: dict, new: dict) -> dict`: return
  - `changed_keys: list[str]`
  - `requires_restart: bool`
  - `reason: str`

Additional required attributes:
- `requires_services: list[str]`
- `optional_services: list[str]`
- `requires_modules: list[str]` (defaults to `[]`)
- `optional_modules: list[str]` (defaults to `[]`)
- `dependency_policy: "strict" | "degraded"`
- `dependency_wait_timeout_s: float`

## Manifest

Every module exposes `get_manifest() -> ModuleManifest`.

Default `BaseModule.get_manifest()` builds the manifest from class attributes:
- identity: `module_id`, `version`, `version_date`
- service dependencies: `requires_services`, `optional_services`
- module dependencies: `requires_modules`, `optional_modules`
- policy: `dependency_policy`, `dependency_wait_timeout_s`
- deprecation fields: `deprecated`, `deprecation_note`

Manager merge rule for module dependencies:
- source A: module manifest defaults (code)
- source B: `config/oa.json -> modules.dependencies`
- merge strategy: union (config extends module defaults, no overwrite)

## Upgrade

- `needs_upgrade(from_version: str, to_version: str) -> bool`
- `upgrade(from_version: str, to_version: str, context: UpgradeContext) -> None`

## Event and service helpers

Base helpers available:
- `emit(event_type, data)`
- `event_subscribe(event_type, handler)`
- `event_unsubscribe(subscription)`
- `service_register(name, func, description="", schema=None)`
- `service_unregister(name)`
- `service_call(name, **kwargs)`
- `heartbeat(ok: bool = True)`
- `set_cycle_time(ms: float)`
- `inc_counter(name: str, n: int = 1)`
- `set_error(err: Exception | str)`

## Diagnostics

Every module exposes diagnostics with defaults:
- `last_heartbeat_ts`
- `last_ok_ts`
- `last_error_ts`
- `last_error`
- `loop_count`
- `last_cycle_ms`
- `avg_cycle_ms`
- `counters`
- `health` (`ok`, `degraded`, `error`)

Health logic:
- `error` if recent error is within grace window.
- `degraded` if heartbeat stale or cycle time too high.
- `ok` otherwise.

Subscriptions and registered services are auto-cleaned during `on_unload()`.

## Optional state hooks

- `export_state() -> dict`
- `import_state(state: dict) -> None`
- `migrate_state_schema(from_version: int, to_version: int, state: dict) -> dict`
  - optional state schema migration hook
  - default base implementation returns state only for same-version, otherwise raises
  - called by manager when persisted state schema version differs from OA default

`module_state` is persisted in `state/<module_id>.json`.
