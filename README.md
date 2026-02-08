# Order Assistant (OA)

Order Assistant (OA) is a Python runtime that manages modules as threads and supports:
- load/unload at runtime
- enable/disable per module
- live config reload from JSON files
- hot-reload via dynamic import
- upgrade flow with persistent state
- daemon `run/ctl`, diagnostics, logbook, validate-config

Core package is `oa_core/`.
Feature modules are plugin-based (`oa.modules`) and opt-in.
Template modules live under `templates/modules/` and are not runtime-discovered.

## Setup

```bash
cd /home/theo/Projekte/order_assistant
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Run

```bash
python3 oa.py run
python3 oa.py ctl status
python3 oa.py ctl list
python3 oa.py ctl store list
python3 oa.py ctl installed
python3 oa.py ctl store install mqtt
python3 oa.py ctl store upgrade
python3 oa.py validate-config
python3 oa.py validate-modules
python3 oa.py diagnostics
python3 oa.py logbook
python3 oa.py info
python3 oa.py version
```

## Config

Main config path:
- `config/oa.json`

Store config is nested under `store` in `config/oa.json`:
- `store.repo_url`: git URL of the monorepo (required)
- `store.branch`: branch name (default `main`)
- `store.cache_dir`: local store cache dir
- `store.refresh_ttl_s`: refresh TTL in seconds (default `300`)
- `store.install_mode`: `wheel` or `pip-git`
- `store.trust`: `pinned` or `head`

Dependency config:
- define module dependencies in `modules.dependencies` in `config/oa.json`
- `requires` are hard dependencies (must start first)
- `optional` are best-effort dependencies
- OA resolves start order deterministically and detects cycles

## Control socket

Default socket path:
- `/run/oa/oa.sock`

Fallback when `/run` is not writable:
- `state/oa.sock`

## Plugin discovery

Primary entry point group:
- `oa.modules`

## Plugins

Install the example plugin package from this repo:

```bash
pip install -e examples/plugin_example_archiver
python3 oa.py validate-config --module archiver_plugin
python3 oa.py ctl enable archiver_plugin
```

See `docs/plugins.md` for packaging and release workflow.

## New module template

Use the golden module generator:

```bash
python3 scripts/oa_new_module.py --id my_module
```

Guide: `templates/MODULE_AUTHORING.md`

## Service deployment

Use:
- `deploy/oa.service`
- `deploy/oa.tmpfiles`
- `deploy/oa-sudoers-example` (optional)

See `docs/runbook.md` for installation steps.

## Logging

Logger root is `oa`:
- `oa`
- `oa.manager`
- `oa.services`
- `oa.event_bus`
- `oa.module.<module_id>`

Default logfile:
- `logs/oa.log`

## MQTT

If `mqtt` is enabled:
- command prefix default: `oa/command`
- status topic default: `oa/status`

## Tests

```bash
pytest -q
```

Framework audit hardening is covered by tests for:
- repeated lifecycle operations and manager stability
- concurrent control calls and queue backpressure paths
- atomic persistence failure paths
- plugin compatibility/deprecation failure handling
