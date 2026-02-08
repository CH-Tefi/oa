from __future__ import annotations

from oa_plugin_template.plugin import TemplatePluginModule, create_module


class _DummyRuntime:
    class _DummyBus:
        def publish(self, *args, **kwargs):
            return None

    event_bus = _DummyBus()


def test_create_module_instantiates() -> None:
    module = create_module(module_id="my_module", runtime=_DummyRuntime(), config={"interval_seconds": 0.1})
    assert module.module_id == "my_module"


def test_load_config_sets_defaults() -> None:
    module = TemplatePluginModule()
    cfg = module.load_config({"interval_seconds": 1})
    assert cfg["interval_seconds"] == 1.0
    assert cfg["log_level"] == "INFO"


def test_status_fields_present() -> None:
    module = TemplatePluginModule()
    status = module.status()
    assert "module_id" in status
    assert "enabled" in status
    assert "running" in status
    assert "version" in status
