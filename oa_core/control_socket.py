"""Local UNIX socket control server and client."""

from __future__ import annotations

import errno
import grp
import json
import logging
import os
import socket
import threading
from pathlib import Path
from typing import Any

from .utils import ensure_dir

LOG = logging.getLogger(__name__)


class ControlSocketServer:
    """UNIX domain socket server for local OA control."""

    def __init__(
        self,
        *,
        manager: Any,
        socket_path: Path,
        stop_event: threading.Event,
        socket_mode: int = 0o660,
        socket_group: str | None = None,
    ) -> None:
        self.manager = manager
        self.socket_path = socket_path
        self.stop_event = stop_event
        self.socket_mode = socket_mode
        self.socket_group = socket_group
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._ready = threading.Event()
        self._startup_error: Exception | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, name="oa-control-socket", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=5.0):
            raise RuntimeError("control socket server failed to start")
        if self._startup_error is not None:
            raise RuntimeError(f"control socket server failed to start: {self._startup_error}")

    def stop(self) -> None:
        self.stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self._cleanup_socket_file()

    def _serve(self) -> None:
        try:
            self._cleanup_socket_file()
            ensure_dir(self.socket_path.parent)

            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._sock = sock
            sock.bind(str(self.socket_path))
            self._apply_socket_permissions()
            sock.listen(20)
            sock.settimeout(0.5)
            self._ready.set()

            while not self.stop_event.is_set():
                try:
                    conn, _ = sock.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                with conn:
                    self._handle_connection(conn)
        except Exception as exc:
            self._startup_error = exc
            self._ready.set()
        finally:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    pass
            self._cleanup_socket_file()

    def _handle_connection(self, conn: socket.socket) -> None:
        conn_file = conn.makefile("rwb")
        try:
            raw = conn_file.readline()
            if not raw:
                return
            request = json.loads(raw.decode("utf-8"))
            response = self._dispatch(request)
        except Exception as exc:
            response = {"ok": False, "error": str(exc)}
        conn_file.write((json.dumps(response, sort_keys=True) + "\n").encode("utf-8"))
        conn_file.flush()

    def _dispatch(self, request: dict[str, Any]) -> dict[str, Any]:
        cmd = str(request.get("cmd", "")).strip()
        module_id = request.get("module_id")
        options = {
            key: value for key, value in request.items() if key not in {"cmd", "module_id"} and value is not None
        }
        if not cmd:
            return {"ok": False, "error": "missing cmd"}
        try:
            result = self.manager.execute(cmd, module_id, **options)
            return {"ok": True, "result": result}
        except Exception as exc:
            LOG.exception("control command failed: %s", cmd)
            return {"ok": False, "error": str(exc)}

    def _cleanup_socket_file(self) -> None:
        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass

    def _apply_socket_permissions(self) -> None:
        try:
            os.chmod(self.socket_path, self.socket_mode)
        except OSError as exc:
            LOG.warning("failed to set socket mode %s on %s: %s", oct(self.socket_mode), self.socket_path, exc)
        if not self.socket_group:
            return
        try:
            gid = grp.getgrnam(self.socket_group).gr_gid
            os.chown(self.socket_path, -1, gid)
        except KeyError:
            LOG.warning("socket group not found: %s", self.socket_group)
        except OSError as exc:
            LOG.warning("failed to set socket group %s on %s: %s", self.socket_group, self.socket_path, exc)


def resolve_socket_path(preferred_path: Path, fallback_path: Path) -> Path:
    """Return preferred UNIX socket path or fallback if preferred is not writable."""

    try:
        ensure_dir(preferred_path.parent)
        test_file = preferred_path.parent / ".oa_write_test"
        with test_file.open("w", encoding="utf-8") as handle:
            handle.write("ok")
        test_file.unlink(missing_ok=True)
        return preferred_path
    except OSError:
        ensure_dir(fallback_path.parent)
        return fallback_path


def parse_socket_mode(value: str | int | None, default: int = 0o660) -> int:
    """Parse symbolic octal mode from config."""

    if value is None:
        return default
    if isinstance(value, int):
        return value
    raw = str(value).strip()
    if raw == "":
        return default
    try:
        return int(raw, 8)
    except ValueError:
        LOG.warning("invalid socket mode %r, using default %s", value, oct(default))
        return default


def resolve_control_socket_path(root: Path, configured_path: str | None) -> Path:
    """Resolve configured or default control socket path."""

    fallback = root / "state" / "oa.sock"
    if configured_path:
        candidate = Path(configured_path)
        if not candidate.is_absolute():
            candidate = root / candidate
        return resolve_socket_path(candidate, fallback)

    preferred = Path("/run/oa/oa.sock")
    return resolve_socket_path(preferred, fallback)


def send_command(socket_path: Path, payload: dict[str, Any], timeout: float = 3.0) -> dict[str, Any]:
    """Send one control command to oa daemon and return JSON response."""

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(str(socket_path))
            sock.sendall((json.dumps(payload, sort_keys=True) + "\n").encode("utf-8"))
            sock_file = sock.makefile("rb")
            raw = sock_file.readline()
            if not raw:
                raise RuntimeError("empty response from daemon")
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM) and socket_path.exists():
            raise RuntimeError(
                "Permission denied for OA control socket. "
                "Check socket group/mode and your user membership."
            ) from exc
        raise RuntimeError("OA daemon not running") from exc

    return json.loads(raw.decode("utf-8"))
