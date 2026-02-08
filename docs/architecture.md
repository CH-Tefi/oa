# Architecture

## Overview

Order Assistant consists of:
- `oa.py`: CLI entry point.
- `oa_core/`: lifecycle, manager, registry, config/state persistence.
- `oa_core/runtime.py`: shared runtime container.
- `oa_core/manifest.py`: unified module manifest.
- `oa_core/event_bus.py`: event publish/subscribe layer.
- `oa_core/services.py`: central service registry (HA-like).
- core control plane services are always active (control socket, registry/state, diagnostics, logbook, config loader).
- feature modules are opt-in and start empty on first boot.
- plugin entry points group `oa.modules` for separately distributed modules.
- `templates/modules/`: module blueprints/examples, never discovered at runtime.
- optional local development package (default disabled): `modules_local/`.
- `config/`: JSON config per module.
- `state/`: persisted module state per module.
  - schema-versioned per module via `state_schema_version`.
- `state/registry.json`: global registry-state for recovery and overview.
- `state/events.log`: lightweight event journal (logbook).

## Runtime

1. `oa.py` reads `config/oa.json`.
2. Logging is initialized.
3. `CommunicationManager` is created with registry, config dir, state dir.
   Module source is selected per module: `auto|local|plugin`.
   Module manifest is cached as single source of truth for module metadata.
4. Enabled feature modules from oa config/registry are started (can be zero).
5. CLI command is executed.
6. Manager persists state and stops all modules on exit.

State persistence lifecycle:
- module state is loaded and schema-migrated before `import_state`.
- schema migration is independent from module semantic version upgrade.
- upgrade flow receives migrated state in `UpgradeContext.old_state`.

## Global Registry State

`state/registry.json` is the single persisted overview across all modules:
- known module ids
- enabled/running flags
- installed version/date
- last_seen_ts, last_start_ts, last_stop_ts
- last_error_ts, last_error

Registry updates are written on lifecycle/config/upgrade actions and error paths.
Writes are atomic (temp file + rename).

Daemon recovery mode:
- if `registry.restore_on_start=true`, startup tries to restore enabled modules from registry.
- otherwise startup uses `enabled_modules` from config.

## Event Bus and Services

OA runtime exposes:
- Event Bus: modules publish events and subscribe to event types.
- Service Registry: modules/core register services and call by name.
- Module diagnostics/health: standard counters, heartbeat, cycle timings.
- Logbook light: EventBus subscriber writing JSONL entries for key lifecycle events.

Hardening guarantees:
- EventBus async queue uses bounded buffering and drop-on-pressure policy.
- ServiceRegistry async queue uses bounded buffering and explicit failure on shutdown/full queue.
- Both EventBus and ServiceRegistry expose runtime metrics (`queue_size`, `queue_maxsize`,
  `dropped_total`, `failed_total`, `stopping`) for diagnostics.

Core registers HA-like services:
- `module.enable`
- `module.disable`
- `module.reload_config`
- `module.hot_reload`
- `module.upgrade`
- `module.status`
- `module.list`
- `logbook.tail`

Modules should use `services.call(...)` instead of direct cross-imports.

## CommunicationManager

`CommunicationManager` controls:
- load/hot-reload
- enable/disable
- status
- config reload
- upgrade

This is the single control surface used by CLI and communication modules.

Dependency policy model:
- Module dependencies:
  - from module manifest (`requires_modules`, `optional_modules`)
  - extended by config (`modules.dependencies`) via union merge
  - drive topological start order and enable cascade
- Service dependencies:
  - from module manifest (`requires_services`, `optional_services`)
  - checked before module start based on policy (`strict|degraded`)
  - do not directly change topological sort

Status output includes dependency health:
- missing required/optional modules
- missing required/optional services
- applied policy and waiting duration

## Plugin discovery and source selection

Discovery is handled by `oa_core/plugin_discovery.py` via `importlib.metadata.entry_points`.

Entry point group:
- `oa.modules`

Entry point name:
- `module_id`

Compatibility contract:
- OA exports `OA_VERSION` and `MODULE_API_VERSION`.
- Plugin metadata must provide:
  - `plugin_version`
  - `requires_oa`
  - `requires_module_api`
- optional:
  - `plugin_id` (default: module id)
  - `capabilities` list

Version gates:
- `requires_oa` is validated against `OA_VERSION`.
- `requires_module_api` is validated against `MODULE_API_VERSION`.
- incompatible plugins are rejected before start and emit `plugin.incompatible`.

Selection rule:
- default boot policy: plugin-only discovery for feature modules.
- `local` source is optional and disabled by default.
- if local development is enabled (`modules.local_enabled=true`), `modules.local_package` is used.

Plugin metadata (distribution/version/import path) is exposed in status output under `source`.

Deprecation policy:
- centralized helper `oa_core.deprecations.warn_deprecated`
- warning logger namespace: `oa.deprecation`
- runtime deprecations are emitted as `runtime.deprecated` events and written to logbook

## Failure isolation

- Module exceptions are isolated in thread guards.
- Manager catches errors during status collection.
- One failing module does not crash manager runtime.
- Repeated lifecycle operations (`enable/disable/stop_all`) are idempotent-safe.
- Concurrent manager actions are serialized via manager lock to avoid state races.
- Persistence paths keep atomic-write guarantees; failed writes do not corrupt existing JSON files.
