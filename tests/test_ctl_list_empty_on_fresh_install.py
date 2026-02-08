from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import oa
from oa_core.module_manager import CommunicationManager
from oa_core.registry import ModuleRegistry


def test_ctl_list_empty_and_core_visible(monkeypatch, tmp_path: Path, capsys) -> None:
    config_dir = tmp_path / "config"
    state_dir = tmp_path / "state"
    config_dir.mkdir()
    state_dir.mkdir()

    cfg = {
        "control_socket": {"path": str(tmp_path / "missing.sock")},
        "modules": {"local_enabled": False, "local_package": "modules_local", "sources": {}, "dependencies": {}},
    }

    monkeypatch.setattr(oa, "_load_main_config", lambda root: (cfg, root / "config" / "oa.json"))
    monkeypatch.setattr(oa, "send_command", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(
        oa,
        "create_manager",
        lambda root: (
            cfg,
            CommunicationManager(
                registry=ModuleRegistry(),
                config_dir=config_dir,
                state_dir=state_dir,
                local_modules_cfg={"enabled": False, "package": "modules_local"},
            ),
        ),
    )

    args_list = argparse.Namespace(
        socket_path=None,
        ctl_command="list",
        ctl_arg1=None,
        ctl_arg2=None,
        store_ref=None,
        show_core=False,
        no_enable=False,
    )
    rc_list = oa.run_ctl(tmp_path, args_list)
    out_list = capsys.readouterr().out
    payload_list = json.loads(out_list)

    args_core = argparse.Namespace(
        socket_path=None,
        ctl_command="list",
        ctl_arg1=None,
        ctl_arg2=None,
        store_ref=None,
        show_core=True,
        no_enable=False,
    )
    rc_core = oa.run_ctl(tmp_path, args_core)
    out_core = capsys.readouterr().out
    payload_core = json.loads(out_core)

    assert rc_list == 0
    assert payload_list["result"]["count"] == 0
    assert payload_list["result"]["modules"] == []

    assert rc_core == 0
    assert payload_core["result"]["count"] > 0
    assert len(payload_core["result"]["core"]) > 0
