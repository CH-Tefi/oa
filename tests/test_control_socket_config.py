from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa_core.control_socket as control_socket


def test_parse_socket_mode() -> None:
    assert control_socket.parse_socket_mode("0660") == 0o660
    assert control_socket.parse_socket_mode("0600") == 0o600
    assert control_socket.parse_socket_mode(None) == 0o660
    assert control_socket.parse_socket_mode("invalid", default=0o640) == 0o640


def test_resolve_control_socket_path_uses_configured_path(tmp_path: Path, monkeypatch) -> None:
    captured: dict[str, Path] = {}

    def fake_resolve(preferred_path: Path, fallback_path: Path) -> Path:
        captured["preferred"] = preferred_path
        captured["fallback"] = fallback_path
        return preferred_path

    monkeypatch.setattr(control_socket, "resolve_socket_path", fake_resolve)
    result = control_socket.resolve_control_socket_path(tmp_path, "state/custom.sock")

    assert result == tmp_path / "state" / "custom.sock"
    assert captured["preferred"] == tmp_path / "state" / "custom.sock"
    assert captured["fallback"] == tmp_path / "state" / "oa.sock"


def test_resolve_control_socket_path_default_runtime_dir(monkeypatch, tmp_path: Path) -> None:
    captured: dict[str, Path] = {}

    def fake_resolve(preferred_path: Path, fallback_path: Path) -> Path:
        captured["preferred"] = preferred_path
        captured["fallback"] = fallback_path
        return preferred_path

    original_exists = Path.exists

    def fake_exists(path: Path) -> bool:
        if str(path) == "/run/oa":
            return True
        return original_exists(path)

    monkeypatch.setattr(control_socket, "resolve_socket_path", fake_resolve)
    monkeypatch.setattr(Path, "exists", fake_exists)
    result = control_socket.resolve_control_socket_path(tmp_path, None)

    assert result == Path("/run/oa/oa.sock")
    assert captured["preferred"] == Path("/run/oa/oa.sock")
    assert captured["fallback"] == tmp_path / "state" / "oa.sock"
