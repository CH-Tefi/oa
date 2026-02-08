"""Minimal JSON web API for module control."""

from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from oa_core.module_base import BaseModule


class WebModule(BaseModule):
    """HTTP API for status and control commands."""

    module_id = "web"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._server: ThreadingHTTPServer | None = None

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        host = str(cfg.get("host", "127.0.0.1"))
        port = int(cfg.get("port", 8080))
        if port <= 0:
            raise ValueError("port must be > 0")
        return {"host": host, "port": port}

    def run(self) -> None:
        cfg = self.get_config()
        module = self

        class Handler(BaseHTTPRequestHandler):
            def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _module_from_path(self) -> tuple[str | None, str | None]:
                path = urlparse(self.path).path
                parts = [part for part in path.split("/") if part]
                if len(parts) != 3 or parts[0] != "modules":
                    return None, None
                return parts[1], parts[2]

            def do_GET(self) -> None:  # noqa: N802
                try:
                    path = urlparse(self.path).path
                    if path == "/modules":
                        self._send_json(200, {"modules": module.service_call("module.list")})
                        return
                    if path == "/status":
                        self._send_json(200, {"status": module.service_call("module.status", module_id=None)})
                        return
                    self._send_json(404, {"error": "not found"})
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})

            def do_POST(self) -> None:  # noqa: N802
                try:
                    module_id, action = self._module_from_path()
                    if not module_id:
                        self._send_json(404, {"error": "not found"})
                        return
                    if action == "enable":
                        self._send_json(
                            200,
                            {"status": module.service_call("module.enable", module_id=module_id)},
                        )
                        return
                    if action == "disable":
                        self._send_json(
                            200,
                            {"status": module.service_call("module.disable", module_id=module_id)},
                        )
                        return
                    if action == "reload-config":
                        self._send_json(
                            200,
                            {"status": module.service_call("module.reload_config", module_id=module_id)},
                        )
                        return
                    if action == "upgrade":
                        self._send_json(
                            200,
                            {"status": module.service_call("module.upgrade", module_id=module_id)},
                        )
                        return
                    self._send_json(404, {"error": "not found"})
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
                module.log.debug("web %s - %s", self.address_string(), format % args)

        self._server = ThreadingHTTPServer((cfg["host"], cfg["port"]), Handler)
        self._server.serve_forever(poll_interval=0.5)

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        super().stop()
