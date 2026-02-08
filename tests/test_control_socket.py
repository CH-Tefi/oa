from __future__ import annotations

import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.control_socket import ControlSocketServer, send_command
from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleDefinition, ModuleRegistry


def test_control_socket_status_enable_disable(tmp_path: Path) -> None:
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
        status_resp = send_command(socket_path, {"cmd": "status"})
        assert status_resp["ok"] is True
        assert status_resp["result"]["features"]["installed"] == 0
        assert status_resp["result"]["core"]["count"] > 0

        enable_resp = send_command(socket_path, {"cmd": "enable", "module_id": "archiver"})
        assert enable_resp["ok"] is True
        assert enable_resp["result"]["enabled"] is True
        assert enable_resp["result"]["running"] is True

        disable_resp = send_command(socket_path, {"cmd": "disable", "module_id": "archiver"})
        assert disable_resp["ok"] is True
        assert disable_resp["result"]["enabled"] is False
    finally:
        server.stop()
        manager.stop_all()


def test_control_socket_daemon_not_running(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="OA daemon not running"):
        send_command(tmp_path / "missing.sock", {"cmd": "status"}, timeout=0.2)
