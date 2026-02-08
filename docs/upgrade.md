# Upgrade

## Persistent state

Each module state file is stored at:
- `state/<module_id>.json`

Schema:

```json
{
  "state_schema_version": 1,
  "installed_version": "1.0.0",
  "installed_date": "2026-02-07",
  "last_upgrade_ts": 0.0,
  "module_state": {}
}
```

Schema notes:
- default schema version is `1`.
- legacy state files without `state_schema_version` are treated as version `0`.
- OA migrates state schema before module `import_state()` and before upgrade checks.
- migration writes are atomic (temp file + rename).
- modules may provide custom migration via `migrate_state_schema(from_version, to_version, state)`.
- CLI helper for legacy files: `python3 oa.py state validate <module_id> --fix`.

## Upgrade flow

When `upgrade <module_id>` is called, manager:

1. stops module
2. hot-loads module code (dynamic import reload)
3. builds `UpgradeContext`
4. calls `needs_upgrade(from_version, to_version)`
5. if needed, calls `upgrade(from_version, to_version, context)`
6. restarts module if it was active before
7. persists updated state and `last_upgrade_ts`

## UpgradeContext

Fields:
- `module_id`
- `state_path`
- `old_state`
- `new_config`
- `shared` (manager and shared references)
