"""Core package for Order Assistant."""

from .module_manager import CommunicationManager, ModuleManager
from .registry import ModuleDefinition, ModuleRegistry, build_default_registry
from .runtime import OARuntime
from .event_bus import EventBus
from .manifest import ModuleManifest
from .services import ServiceRegistry
from .upgrade_context import UpgradeContext

__all__ = [
    "CommunicationManager",
    "EventBus",
    "OARuntime",
    "ModuleManager",
    "ModuleRegistry",
    "ModuleDefinition",
    "ModuleManifest",
    "ServiceRegistry",
    "UpgradeContext",
    "build_default_registry",
]
