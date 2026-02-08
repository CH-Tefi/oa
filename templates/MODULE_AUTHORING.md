# Module Authoring

Use this flow to create a new OA module quickly and consistently.

## 1. Generate scaffold

```bash
python3 scripts/oa_new_module.py --id my_module
```

Generated files:
- `modules/my_module.py`
- `config/my_module.json`
- `docs/modules/my_module.md` (default enabled)

## 2. Configure module

Edit `config/my_module.json`:
- set `enabled` as needed
- tune `loop_interval_s`
- set `log_level`
- adjust dependency fields if required

## 3. Wire dependencies

Declare startup order in `config/oa.json`:

```json
{
  "modules": {
    "dependencies": {
      "my_module": {
        "requires": ["archiver"],
        "optional": ["mqtt"]
      }
    }
  }
}
```

## 4. Validate before run/reload

```bash
python3 oa.py validate-config --module my_module --print-normalized
python3 oa.py validate-modules
pytest -q
```

## 5. Start and control

```bash
python3 oa.py run
python3 oa.py ctl enable my_module
python3 oa.py ctl status
python3 oa.py diagnostics --module my_module
```

## Best practices

- Keep `load_config` strict and return normalized values.
- Default `diff_config` policy should be safe:
  - `log_level` can be live.
  - other keys require restart.
- Call `heartbeat`, `set_cycle_time`, and `inc_counter` in each loop.
- Emit clear events for key actions.
- Expose minimal services with stable schemas.
- Prefer degraded mode only when partial operation is valid.
- Keep `status()` compact; put detailed counters in diagnostics.
- If extending `on_unload`, call `super().on_unload()` for cleanup.
- Ensure module passes contract checks from `oa_core.module_contract` (version 1).

## Conformance tests

Contract version: `MODULE_CONTRACT_VERSION = 1`.

Test paths:
- `tests/test_module_conformance.py`
- CLI report: `python3 oa.py validate-modules`

Typical failures:
- missing class attributes (`requires_services`, `dependency_policy`, ...)
- `status()` missing required keys (`health` included)
- `diff_config()` missing contract keys
- `load_config({})` not handling defaults

## Service usage example

- provider module registers `my_module.do_thing`
- consumer module calls:

```python
result = self.service_call("my_module.do_thing", payload={"action": "ping"})
```
