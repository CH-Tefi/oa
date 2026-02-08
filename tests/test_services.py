from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.services import ServiceRegistry


def test_services_register_call_return_value() -> None:
    services = ServiceRegistry()
    services.register("math.add", lambda a, b: a + b, description="add two numbers")
    assert services.call("math.add", a=2, b=3) == 5
    services.stop()


def test_services_duplicate_register_error() -> None:
    services = ServiceRegistry()
    services.register("dup", lambda: 1)
    with pytest.raises(ValueError):
        services.register("dup", lambda: 2)
    services.stop()


def test_services_unregister_then_call_error() -> None:
    services = ServiceRegistry()
    services.register("tmp", lambda: 1)
    services.unregister("tmp")
    with pytest.raises(KeyError):
        services.call("tmp")
    services.stop()
