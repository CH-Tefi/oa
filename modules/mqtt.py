"""Optional MQTT communication module."""

from __future__ import annotations

import logging
from typing import Any

from oa_core.module_base import BaseModule
from oa_core.utils import now_iso


class MQTTModule(BaseModule):
    """MQTT stub that can run with or without paho-mqtt installed."""

    module_id = "mqtt"
    version = "1.0.0"
    version_date = "2026-02-07"

    def __init__(self) -> None:
        super().__init__()
        self.log = logging.getLogger(f"oa.module.{self.module_id}")
        self._client: Any = None
        self._status_messages = 0

    def load_config(self, cfg: dict[str, Any]) -> dict[str, Any]:
        host = str(cfg.get("host", "127.0.0.1"))
        port = int(cfg.get("port", 1883))
        command_prefix = str(cfg.get("command_prefix", "oa/command"))
        status_topic = str(cfg.get("status_topic", "oa/status"))
        publish_interval = float(cfg.get("publish_interval", 3.0))
        if port <= 0:
            raise ValueError("port must be > 0")
        if publish_interval <= 0:
            raise ValueError("publish_interval must be > 0")
        return {
            "host": host,
            "port": port,
            "command_prefix": command_prefix.rstrip("/"),
            "status_topic": status_topic,
            "publish_interval": publish_interval,
        }

    def on_load(self) -> None:
        self.service_register(
            "mqtt.publish",
            self._service_publish,
            description="Publish message via mqtt module",
            schema={"topic": "str", "payload": "Any"},
        )
        self.event_subscribe("archiver.snapshot", self._on_archiver_snapshot)

    def run(self) -> None:
        config = self.get_config()
        self._client = self._create_client(config)
        while not self._stop_event.wait(config["publish_interval"]):
            self._publish_status()

    def _create_client(self, config: dict[str, Any]) -> Any:
        del config
        try:
            import paho.mqtt.client as mqtt  # type: ignore
        except Exception:
            self.log.info("paho-mqtt not installed, MQTT module running in stub mode")
            return None

        client = mqtt.Client()
        client.on_message = self._on_message
        client.connect(self.get_config()["host"], self.get_config()["port"], 30)
        topic = f"{self.get_config()['command_prefix']}/+"
        client.subscribe(topic)
        client.loop_start()
        return client

    def _publish_status(self) -> None:
        status_payload = {
            "ts": now_iso(),
            "status": self._manager.status() if self._manager else {},
        }
        self._status_messages += 1
        if self._client is None:
            self.log.debug("mqtt stub publish: %s", status_payload)
            return
        try:
            self._client.publish(self.get_config()["status_topic"], str(status_payload))
        except Exception as exc:
            self._last_error = str(exc)

    def _service_publish(self, topic: str, payload: Any) -> dict[str, Any]:
        if self._client is None:
            self.log.info("mqtt stub publish topic=%s payload=%s", topic, payload)
            return {"published": False, "mode": "stub"}
        self._client.publish(topic, str(payload))
        return {"published": True, "mode": "mqtt"}

    def _on_archiver_snapshot(self, event: Any) -> None:
        if self._client is None:
            return
        try:
            self._client.publish("oa/events/archiver.snapshot", str(event.data))
        except Exception as exc:
            self._last_error = str(exc)

    def _on_message(self, _client: Any, _userdata: Any, message: Any) -> None:
        try:
            topic = str(message.topic)
            payload = message.payload.decode("utf-8").strip().lower()
            parts = topic.split("/")
            module_id = parts[-1]
            if not self._manager:
                return
            if payload == "enable":
                self._manager.enable_module(module_id)
            elif payload == "disable":
                self._manager.disable_module(module_id)
            elif payload == "reload-config":
                self._manager.reload_config(module_id)
            elif payload == "upgrade":
                self._manager.upgrade_module(module_id)
            elif payload == "hot-reload":
                self._manager.hot_reload_module(module_id)
        except Exception as exc:
            self._last_error = str(exc)

    def stop(self) -> None:
        if self._client is not None:
            try:
                self._client.loop_stop()
                self._client.disconnect()
            except Exception:
                pass
        super().stop()

    def export_state(self) -> dict[str, Any]:
        return {"status_messages": self._status_messages}

    def import_state(self, state: dict[str, Any]) -> None:
        self._status_messages = int(state.get("status_messages", 0))
