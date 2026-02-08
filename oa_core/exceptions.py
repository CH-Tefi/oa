"""Custom exceptions for OA runtime."""


class OAError(Exception):
    """Base OA exception."""


class ModuleNotFoundError(OAError):
    """Raised when a module id is unknown in registry."""


class ModuleLoadError(OAError):
    """Raised when a module cannot be loaded."""


class ModuleConfigError(OAError):
    """Raised when module configuration is invalid."""


class ModuleUpgradeError(OAError):
    """Raised when module upgrade fails."""


class PluginCompatibilityError(ModuleLoadError):
    """Raised when a plugin does not satisfy compatibility gates."""
