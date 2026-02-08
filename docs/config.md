# Config

## Paths

- Global runtime config: `config/oa.json`
- Per module config: `config/<module_id>.json`

## oa.json

Example:

```json
{
  "enabled_modules": [],
  "diagnostics": {
    "heartbeat_stale_seconds": 30,
    "error_grace_seconds": 60
  },
  "registry": {
    "enabled": true,
    "path": "state/registry.json",
    "restore_on_start": false,
    "persist_interval_seconds": 5
  },
  "control_socket": {
    "path": "/run/oa/oa.sock",
    "mode": "0660",
    "group": "oa"
  },
  "startup": {
    "validate_config": false
  },
  "event_bus": {
    "enabled": true,
    "async_publish": true,
    "queue_size": 2048,
    "worker_threads": 1
  },
  "services": {
    "async_call": false,
    "queue_size": 256,
    "worker_threads": 1
  },
  "modules": {
    "sources": {},
    "dependencies": {},
    "local_enabled": false,
    "local_package": "modules_local"
  },
  "store": {
    "repo_url": "git@dev.example:oa/store.git",
    "branch": "main",
    "cache_dir": "/var/lib/oa/store_cache",
    "refresh_ttl_s": 300,
    "install_mode": "wheel",
    "trust": "pinned",
    "allow_systemd_restart": false
  },
  "logbook": {
    "enabled": true,
    "path": "state/events.log",
    "max_lines": 5000,
    "flush_each_write": true,
    "include_data": true
  },
  "logging": {
    "level_default": "INFO",
    "console_enabled": true,
    "console_level": "INFO",
    "file_enabled": true,
    "file_path": "logs/oa.log",
    "rotation": { "type": "time", "when": "midnight" },
    "retention_days": 14,
    "utc_timestamps": false,
    "format": "%(asctime)s %(levelname)s %(name)s: %(message)s"
  }
}
```

Diagnostics keys:
- `diagnostics.heartbeat_stale_seconds`: stale heartbeat threshold.
- `diagnostics.error_grace_seconds`: duration where recent errors force health=`error`.

Registry keys:
- `registry.enabled`: enable global registry persistence.
- `registry.path`: registry file path (default `state/registry.json`).
- `registry.restore_on_start`: restore enabled modules from registry in `run` mode.
- `registry.persist_interval_seconds`: write debounce interval.

Control socket keys:
- `control_socket.path`: socket path used by daemon and `ctl`.
- `control_socket.mode`: unix socket file mode as octal string, example `"0660"`.
- `control_socket.group`: optional group name for socket ownership. Empty means no group change.

Startup keys:
- `startup.validate_config`: run preflight config validation at daemon startup. If errors exist, startup aborts.

Conflict rule:
- if `registry.restore_on_start=true`, registry enabled-state wins for daemon startup.
- if disabled or registry has no enabled modules, `enabled_modules` from config is used.

Event bus keys:
- `event_bus.enabled`: enable/disable event bus runtime.
- `event_bus.async_publish`: use worker queue for publish dispatch.
- `event_bus.queue_size`: async queue capacity.
- `event_bus.worker_threads`: number of worker threads.

Services keys:
- `services.async_call`: enable async service worker queue.
- `services.queue_size`: async service queue capacity.
- `services.worker_threads`: number of service workers.

Module source keys:
- `modules.sources`: mapping of `module_id -> source`.
- source values:
  - `auto`: plugin entry point; local is considered only when `modules.local_enabled=true`.
  - `local`: force local import from `modules.local_package`.
  - `plugin`: force plugin entry point in group `oa.modules`.
- `modules.local_enabled`: enable local package discovery (default `false`).
- `modules.local_package`: package name for local development modules (default `modules_local`).

Module dependency keys:
- `modules.dependencies`: mapping of `module_id -> dependency config`.
- dependency config formats:
  - list shorthand: `["dep_a", "dep_b"]` means required dependencies.
  - object form:
    - `requires`: hard dependencies. OA starts/enables them first. Missing ones are errors.
    - `optional`: soft dependencies. OA tries to start them first, but continues if unavailable.
- start order is deterministic via topological sort over `requires`.
- cycles in `requires` are rejected by `validate-config` and at runtime.

Store keys:
- `store.repo_url`: git URL of the module monorepo.
- `store.branch`: branch used for refresh/list operations.
- `store.cache_dir`: local cache path (repo clone and wheels).
- `store.refresh_ttl_s`: fetch TTL in seconds (default `300`).
- `store.install_mode`: `wheel` or `pip-git`.
- `store.trust`: `pinned` or `head`.
- `store.allow_systemd_restart`: allow restart request flag after install/upgrade.

Dependency merge rule:
- module code declares defaults via `get_manifest()` (`requires_modules`, `optional_modules`).
- config `modules.dependencies` extends those defaults.
- merge strategy is union (config adds, does not delete module-declared dependencies).

Dependency policy separation:
- module dependencies (`requires_modules`, `optional_modules`):
  - affect start order and enable cascade.
- service dependencies (`requires_services`, `optional_services`):
  - do not affect topological order directly.
  - checked at startup; strict policy can block start, degraded policy allows start with missing dependencies.

Status dependency diagnostics fields:
- `dependencies.modules.required_missing`
- `dependencies.modules.optional_missing`
- `dependencies.services.required_missing`
- `dependencies.services.optional_missing`
- `dependencies.policy_applied`
- `dependencies.waited_s`

Plugin compatibility diagnostics:
- if plugin metadata is missing, plugin is incompatible.
- if `requires_oa` does not match `OA_VERSION`, plugin is incompatible.
- if `requires_module_api` does not match `MODULE_API_VERSION`, plugin is incompatible.
- `module.status` includes plugin compatibility details:
  - `plugin_version`
  - `requires_oa`
  - `requires_module_api`
  - `compatibility.ok` and `compatibility.reason`

Logbook keys:
- `logbook.enabled`: enable lightweight event journal.
- `logbook.path`: JSONL output file path.
- `logbook.max_lines`: keep only newest N entries.
- `logbook.retention_days`: optional time-based retention.
- `logbook.flush_each_write`: flush file after each append.
- `logbook.include_data`: include event payload in entries.

Logging keys:
- `logging.level_default`: fallback level for oa core and modules.
- `logging.console_enabled`: enable stdout/stderr logging.
- `logging.console_level`: level for console handler.
- `logging.file_enabled`: enable file logging.
- `logging.file_path`: target log file.
- `logging.rotation`: either time-based or size-based rotation.
- `logging.retention_days`: retention for rotated logs (time rotation).
- `logging.utc_timestamps`: use UTC timestamps if true.
- `logging.format`: shared message format.

## Module config rules

- Must be valid JSON object.
- Validation is module specific via `load_config`.
- Defaults are injected by `load_config`.
- Runtime reload uses `reload-config <module_id>` or web endpoint.
- Optional `log_level` overrides this module logger only.

Use `python3 oa.py validate-config --print-normalized` to view normalized configs.
Use `--strict` to make warnings return non-zero (exit code `1`).
Deprecation warnings are reported under warnings and also count in strict mode.

## Live config workflow

1. Edit `config/<module_id>.json`.
2. Execute `python oa.py reload-config <module_id>`.
3. Manager validates and checks `diff_config(old, new)`.
4. If `requires_restart=false`: config applies live.
5. If `requires_restart=true`: manager performs stop/start if module is running.

`log_level` should usually apply live without restart.
