"""Example strategy module."""

from __future__ import annotations

import logging
import time
from typing import Any

from oa_core.module_base import BaseModule


class _StrategyBase(BaseModule):
    """Shared loop for strategy threads."""

    module_id = "strategy_base"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._cycles = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        interval_seconds = float(cfg.get("interval_seconds", 1.0))
        if interval_seconds <= 0:
            raise ValueError("interval_seconds must be > 0")
        return {"interval_seconds": interval_seconds}

    def run(self) -> None:
        while not self._stop_event.wait(self.get_config()["interval_seconds"]):
            cycle_start = time.perf_counter()
            self.execute_cycle()
            self._cycles += 1
            self.heartbeat(ok=True)
            self.inc_counter("strategy_cycles")
            self.set_cycle_time((time.perf_counter() - cycle_start) * 1000.0)

    def execute_cycle(self) -> None:
        raise NotImplementedError

    def export_state(self) -> dict[str, Any]:
        return {"cycles": self._cycles}

    def import_state(self, state: dict[str, Any]) -> None:
        self._cycles = int(state.get("cycles", 0))


class StrategyExampleModule(_StrategyBase):
    """Simple strategy with runtime adjustable config."""

    module_id = "strategy_example"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self._orders_emitted = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        base = super().load_config(cfg)
        risk_limit = float(cfg.get("risk_limit", 0.02))
        symbol = str(cfg.get("symbol", "BTCUSDT"))
        if not 0 < risk_limit <= 1.0:
            raise ValueError("risk_limit must be between 0 and 1")
        base.update({"risk_limit": risk_limit, "symbol": symbol})
        return base

    def execute_cycle(self) -> None:
        self._orders_emitted += 1
        self.inc_counter("orders_emitted")

    def upgrade(self, from_version: str, to_version: str, context: Any) -> None:
        old_count = int(context.old_state.get("module_state", {}).get("orders_emitted", 0))
        self._orders_emitted = old_count
        _ = (from_version, to_version)

    def export_state(self) -> dict[str, Any]:
        state = super().export_state()
        state["orders_emitted"] = self._orders_emitted
        return state

    def import_state(self, state: dict[str, Any]) -> None:
        super().import_state(state)
        self._orders_emitted = int(state.get("orders_emitted", 0))
