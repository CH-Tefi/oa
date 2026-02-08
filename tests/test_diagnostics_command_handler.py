from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.control_socket import ControlSocketServer, send_command
from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_diagnostics_command_handler_schema(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()
    (config_dir / "archiver.json").write_text(
        '{"interval_seconds": 0.01, "max_batch_size": 50}\n',
        encoding="utf-8",
    )

    registry = ModuleRegistry()
    registry.register(
        ModuleDefinition(
            module_id="archiver",
            class_name="ArchiverModule",
            config_file="archiver.json",
        )
    )
    manager = CommunicationManager(registry=registry, config_dir=config_dir, state_dir=state_dir)
    stop_event = threading.Event()
    socket_path = tmp_path / "oa.sock"
    server = ControlSocketServer(manager=manager, socket_path=socket_path, stop_event=stop_event)
    try:
        server.start()
    except RuntimeError as exc:
        if "Operation not permitted" in str(exc):
            pytest.skip("UNIX sockets not permitted in this environment")
        raise
    try:
        response = send_command(socket_path, {"cmd": "diagnostics"})
        assert response["ok"] is True
        assert "result" in response
        assert "modules" in response["result"]
        assert "archiver" in response["result"]["modules"]
        archiver = response["result"]["modules"]["archiver"]
        assert "diagnostics" in archiver
        assert "health" in archiver["diagnostics"]
    finally:
        server.stop()
        manager.stop_all()
