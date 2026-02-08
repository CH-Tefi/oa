# Plugins

## Overview

Order Assistant supports externally distributed modules via Python entry points in group `oa.modules`.
Feature modules are installable only when packaged as plugins (entry points).
Template examples live under `templates/modules/` and are never runtime-discovered.

Compatibility gates are enforced before plugin start:
- `requires_oa` must match current `OA_VERSION`
- `requires_module_api` must match current `MODULE_API_VERSION`

Deprecation policy:
- deprecations are logged via `oa.deprecation`, exposed as validate warnings, and emitted to logbook as runtime deprecation events when runtime is active.

## Build a plugin

1. Start from `templates/plugin_template/`.
2. Set package name and module id.
3. Keep entry point mapping:

```toml
[project.entry-points."oa.modules"]
my_module = "oa_plugin_template.plugin:create_module"
```

4. Provide metadata in plugin module:

```python
PLUGIN_METADATA = {
  "plugin_version": "0.1.0",
  "requires_oa": ">=1.0,<2.0",
  "requires_module_api": "==1"
}
```

## Test and build

Inside plugin repo:

```bash
pip install -e ".[dev]"
pytest -q
python -m build
python -m twine check dist/*
```

Template shortcut:

```bash
./scripts/release_check.sh
```

## Publish a wheel

Typical flow:
1. Bump version in `pyproject.toml` and `CHANGELOG.md`.
2. Build artifacts (`python -m build`).
3. Validate metadata (`twine check dist/*`).
4. Upload to your index (for example with twine).

## Install on target host

```bash
pip install <plugin-wheel-or-index-ref>
python3 oa.py validate-config --module my_module
python3 oa.py ctl enable my_module
```

For strict plugin source usage, set in `config/oa.json`:

```json
{
  "modules": {
    "sources": {
      "my_module": "plugin"
    },
    "local_enabled": false
  }
}
```

## Upgrade story

SemVer recommendations:
- patch: bugfix, no behaviour break
- minor: backward compatible feature
- major: breaking changes

Runtime notes:
- production upgrade path: `pip install -U <plugin>` + service restart
- OA `hot-reload` is useful for development, but package upgrades in production should use process restart
- module `upgrade()` handles module-level state migration when plugin/module version changes
- installed module versions are persisted in module state and registry for visibility

## Troubleshooting

- `plugin incompatible`:
  - check `requires_oa` and `requires_module_api` in metadata
  - run `python3 oa.py validate-config --module <id>`
- plugin not discovered:
  - verify entry point group/name and installation environment
- plugin loads local file instead:
  - set `modules.sources.<id> = "plugin"`
