from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_base import BaseModule
from oa_core.runtime import OARuntime


class DummyModule(BaseModule):
    module_id = "dummy"
    version = "1.0.0"
    version_date = "2026-02-08"

    def load_config(self, cfg: dict) -> dict:
        return dict(cfg)


def test_diagnostics_health_transitions() -> None:
    runtime = OARuntime(
        {
            "event_bus": {"enabled": False},
            "services": {"async_call": False},
            "diagnostics": {"heartbeat_stale_seconds": 0.05, "error_grace_seconds": 0.2},
        }
    )
    module = DummyModule()
    module.set_runtime(runtime)
    module.reload_config({})

    module.heartbeat(ok=True)
    module.set_cycle_time(12.0)
    module.inc_counter("events_published")
    diag_ok = module.diagnostics()
    assert diag_ok["health"] == "ok"
    assert diag_ok["counters"]["events_published"] == 1

    module.set_error("boom")
    diag_error = module.diagnostics()
    assert diag_error["health"] == "error"

    time.sleep(0.25)
    diag_degraded = module.diagnostics()
    assert diag_degraded["health"] == "degraded"
    runtime.close()
