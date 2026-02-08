from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa import format_diagnostics_table


def test_format_diagnostics_table_contains_header_and_row() -> None:
    data = {
        "archiver": {
            "enabled": True,
            "running": True,
            "diagnostics": {
                "health": "ok",
                "last_heartbeat_ts": 1.0,
                "last_error_ts": 0.0,
                "last_cycle_ms": 12.3,
                "avg_cycle_ms": 10.1,
                "counters": {"events_published": 4, "orders_emitted": 2},
            },
        }
    }

    output = format_diagnostics_table(data)
    assert "module_id" in output
    assert "health" in output
    assert "archiver" in output
