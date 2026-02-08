from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa


def test_state_validate_strict_schema_version_behavior(tmp_path: Path, monkeypatch) -> None:
    state_path = tmp_path / "strict_mod.json"
    state_path.write_text(
        json.dumps(
            {
                "state_schema_version": 99,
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
        ["oa.py", "state", "validate", "strict_mod", "--path", str(state_path)],
    )
    rc_non_strict = oa.main()
    assert rc_non_strict == 1

    monkeypatch.setattr(
        sys,
        "argv",
        ["oa.py", "state", "validate", "strict_mod", "--strict", "--path", str(state_path)],
    )
    rc_strict = oa.main()
    assert rc_strict == 2
