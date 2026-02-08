"""Deprecation policy helpers."""

from __future__ import annotations

import logging
from typing import Any, Callable

DEPRECATION_POLICY_VERSION = 1

LOG = logging.getLogger("oa.deprecation")
_SEEN: set[str] = set()


def warn_deprecated(
    key: str,
    message: str,
    *,
    once_key: str | None = None,
    emit_event: Callable[[dict[str, Any]], None] | None = None,
) -> bool:
    """Emit one deprecation warning with optional runtime event."""

    marker = once_key or key
    if marker in _SEEN:
        return False
    _SEEN.add(marker)
    LOG.warning("deprecated %s: %s", key, message)
    if emit_event is not None:
        try:
            emit_event(
                {
                    "key": key,
                    "message": message,
                    "policy_version": DEPRECATION_POLICY_VERSION,
                }
            )
        except Exception:
            LOG.exception("failed to emit deprecation event for %s", key)
    return True
