# OA Plugin Template

This template is a starting point for a separately distributed OA plugin.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

## Install in OA host

```bash
pip install .
python3 /path/to/order_assistant/oa.py validate-config --module my_module
python3 /path/to/order_assistant/oa.py ctl enable my_module
```

## Entry point

The plugin is registered via:

```toml
[project.entry-points."oa.modules"]
my_module = "oa_plugin_template.plugin:create_module"
```

## Metadata contract

Define compatibility metadata in `PLUGIN_METADATA` (or `get_plugin_metadata()`):
- `plugin_version`
- `requires_oa`
- `requires_module_api`
- optional `plugin_id`, `capabilities`

## Release

Run:

```bash
./scripts/release_check.sh
```

Then publish wheel/sdist with your package workflow (for example twine upload).
