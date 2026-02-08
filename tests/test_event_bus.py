from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.event_bus import EventBus


def test_event_bus_subscribe_publish() -> None:
    bus = EventBus(enabled=True, async_publish=False)
    seen: list[dict] = []

    def handler(event: object) -> None:
        seen.append({"event": event})

    sub = bus.subscribe("test.event", handler)
    bus.publish("test.event", {"value": 1}, source="test")
    assert len(seen) == 1
    bus.unsubscribe(sub)
    bus.stop()


def test_event_bus_handler_exception_isolated() -> None:
    bus = EventBus(enabled=True, async_publish=False)
    called = {"ok": 0}

    def bad_handler(_event: object) -> None:
        raise RuntimeError("boom")

    def good_handler(_event: object) -> None:
        called["ok"] += 1

    bus.subscribe("x", bad_handler)
    bus.subscribe("x", good_handler)
    bus.publish("x", {"value": 2})
    assert called["ok"] == 1
    bus.stop()


def test_event_bus_async_publish() -> None:
    bus = EventBus(enabled=True, async_publish=True, queue_size=16, worker_threads=1)
    hit = threading.Event()

    def handler(_event: object) -> None:
        hit.set()

    bus.subscribe("async.event", handler)
    bus.publish("async.event", {"value": 3})
    assert hit.wait(timeout=1.0)
    bus.stop()
