"""Upgrade context passed into module upgrades."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict


@dataclass
class UpgradeContext:
    module_id: str
    state_path: Path
    old_state: Dict[str, Any]
    new_config: Dict[str, Any]
    shared: Dict[str, Any] = field(default_factory=dict)
