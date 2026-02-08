from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.module_base import BaseModule


class DummyManifestModule(BaseModule):
    module_id = "dummy_manifest"
    version = "1.2.3"
    version_date = "2026-02-08"
    requires_services = ["svc.required"]
    optional_services = ["svc.optional"]
    requires_modules = ["mod_a"]
    optional_modules = ["mod_b"]
    dependency_policy = "degraded"
    dependency_wait_timeout_s = 3.5

    def load_config(self, cfg):
        return dict(cfg)


def test_manifest_defaults_from_base_module() -> None:
    module = DummyManifestModule()
    manifest = module.get_manifest()
    data = manifest.to_dict()
    assert data["module_id"] == "dummy_manifest"
    assert data["version"] == "1.2.3"
    assert data["version_date"] == "2026-02-08"
    assert data["requires_services"] == ["svc.required"]
    assert data["optional_services"] == ["svc.optional"]
    assert data["requires_modules"] == ["mod_a"]
    assert data["optional_modules"] == ["mod_b"]
    assert data["dependency_policy"] == "degraded"
    assert data["dependency_wait_timeout_s"] == 3.5
