# Module Templates

This directory contains blueprint modules and examples only.

They are not discovered or loaded by OA runtime boot policy.

Feature module discovery is plugin-first via entry points (`oa.modules`).
Local development modules are optional and must be explicitly enabled via `config/oa.json`:

```json
{
  "modules": {
    "local_enabled": true,
    "local_package": "modules_local"
  }
}
```
