from __future__ import annotations

from pathlib import Path

from oa_core.runtime import OARuntime


class _DummyManager:
    def enable_module(self, module_id):
        return {"module_id": module_id}

    def disable_module(self, module_id):
        return {"module_id": module_id}

    def reload_config(self, module_id):
        return {"module_id": module_id}

    def hot_reload_module(self, module_id):
        return {"module_id": module_id}

    def upgrade_module(self, module_id):
        return {"module_id": module_id}

    def status(self, module_id=None, include_diagnostics=True, include_registry=False):
        return {}

    def list_modules(self, include_diagnostics=False, include_registry=False, include_source=False):
        return []


def test_logbook_event_subscription_writes_entry(tmp_path: Path) -> None:
    runtime = OARuntime(
        {
            "_root_path": str(tmp_path),
            "event_bus": {"enabled": True, "async_publish": False},
            "services": {"async_call": False},
            "logbook": {
                "enabled": True,
                "path": "state/events.log",
                "max_lines": 100,
                "flush_each_write": True,
                "include_data": True,
            },
        }
    )
    runtime.set_manager(_DummyManager())

    runtime.event_bus.publish("module.enabled", {"module_id": "archiver"}, source="test")
    entries = runtime.logbook_reader.tail(10) if runtime.logbook_reader is not None else []

    assert entries
    assert entries[-1]["event_type"] == "module.enabled"
    assert entries[-1]["module_id"] == "archiver"
    runtime.close()
