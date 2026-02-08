from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa


def test_state_dump_outputs_keys(tmp_path: Path, monkeypatch, capsys) -> None:
    state_path = tmp_path / "mod_x.json"
    state_path.write_text(
        json.dumps(
            {
                "state_schema_version": 1,
                "installed_version": "1.0.0",
                "installed_date": "2026-02-08",
                "last_upgrade_ts": 0.0,
                "module_state": {"counter": 3},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["oa.py", "state", "dump", "mod_x", "--path", str(state_path)],
    )
    rc = oa.main()
    output = capsys.readouterr().out
    assert rc == 0
    assert '"installed_version": "1.0.0"' in output
    assert '"module_state"' in output
