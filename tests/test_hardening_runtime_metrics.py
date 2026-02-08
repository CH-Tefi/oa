from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa
from oa_core.event_bus import EventBus
from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleDefinition, ModuleRegistry
from oa_core.services import ServiceRegistry


def test_event_bus_overflow_and_publish_while_stopping() -> None:
    bus = EventBus(enabled=True, async_publish=True, queue_size=1, worker_threads=1)
    blocker = threading.Event()

    def _slow_handler(_event):
        blocker.wait(timeout=0.3)

    bus.subscribe("evt", _slow_handler)
    bus.publish("evt", {"n": 1})
    for _ in range(20):
        bus.publish("evt", {"n": 2})
    bus.stop()
    blocker.set()

    bus.publish("evt", {"n": 99})
    stats = bus.stats()
    assert stats["published_total"] >= 1
    assert stats["dropped_total"] >= 1


def test_services_call_async_while_shutdown_fails_cleanly() -> None:
    registry = ServiceRegistry(async_call=True, queue_size=1, worker_threads=1)
    registry.register("slow.echo", lambda value: value)
    registry.stop()
    with pytest.raises(RuntimeError, match="stopping"):
        registry.call_async("slow.echo", value="x")


def test_diagnostics_response_contains_runtime_metrics(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        json.dumps({"interval_seconds": 0.01, "max_batch_size": 10}) + "\n",
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(ModuleDefinition(module_id="archiver", class_name="ArchiverModule", config_file="archiver.json"))
    manager = CommunicationManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    try:
        payload = manager.execute("diagnostics")
        assert "modules" in payload
        assert "runtime" in payload
        assert "event_bus" in payload["runtime"]
        assert "services" in payload["runtime"]
    finally:
        manager.stop_all()


def test_oa_info_command_outputs_versions(monkeypatch, capsys) -> None:
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(sys, "argv", ["oa.py", "info"])
    rc = oa.main()
    output = capsys.readouterr().out
    assert rc == 0
    assert '"oa_version"' in output
    assert '"module_api_version"' in output
    assert '"python_version"' in output
