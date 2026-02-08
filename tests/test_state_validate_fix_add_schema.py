from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa
from oa_core.utils import read_json


def test_state_validate_fix_adds_schema_version(tmp_path: Path, monkeypatch) -> None:
    state_path = tmp_path / "legacy_mod.json"
    state_path.write_text(
        json.dumps(
            {
                "installed_version": "1.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 0.0,
                "module_state": {},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["oa.py", "state", "validate", "legacy_mod", "--fix", "--path", str(state_path)],
    )
    rc = oa.main()
    fixed = read_json(state_path, {})
    assert rc == 0
    assert fixed["state_schema_version"] == 1
