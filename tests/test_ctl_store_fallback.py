from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa


class _FakeManager:
    def __init__(self) -> None:
        self.calls = []
        self.runtime = type("Runtime", (), {"close": lambda self: None})()

    def execute(self, action, module_id=None, **options):
        self.calls.append((action, module_id, dict(options)))
        return {"ok": True, "action": action, "module_id": module_id, "options": dict(options)}

    def stop_all(self) -> None:
        return None


def test_run_ctl_store_install_fallback_to_local(monkeypatch, tmp_path: Path, capsys) -> None:
    cfg = {"control_socket": {"path": str(tmp_path / "missing.sock")}}
    monkeypatch.setattr(oa, "_load_main_config", lambda root: (cfg, root / "config" / "oa.json"))
    monkeypatch.setattr(oa, "send_command", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("down")))

    fake = _FakeManager()
    monkeypatch.setattr(oa, "create_manager", lambda root: (cfg, fake))

    args = argparse.Namespace(
        socket_path=None,
        ctl_command="store",
        ctl_arg1="install",
        ctl_arg2="mqtt",
        store_ref="v1.2.0",
        no_enable=True,
    )
    rc = oa.run_ctl(tmp_path, args)
    out = capsys.readouterr().out

    assert rc == 0
    assert '"fallback": "local"' in out
    assert fake.calls == [("store_install", "mqtt", {"ref": "v1.2.0", "enable": False})]
