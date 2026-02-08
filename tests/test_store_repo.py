from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oa_core.store_repo import GitStore, StoreModule, is_newer_version


class _Proc:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_store_list_scans_plugins_and_ttl(monkeypatch, tmp_path: Path) -> None:
    cache_dir = tmp_path / "store_cache"
    repo_dir = cache_dir / "repo"
    calls: list[list[str]] = []

    def fake_run(cmd, check=False, capture_output=True, text=True):
        calls.append(list(cmd))
        if cmd[:2] == ["git", "clone"]:
            (repo_dir / ".git").mkdir(parents=True, exist_ok=True)
            mqtt_dir = repo_dir / "plugins" / "mqtt"
            mqtt_dir.mkdir(parents=True, exist_ok=True)
            (mqtt_dir / "pyproject.toml").write_text(
                """
[project]
name = "oa-mqtt"
version = "1.2.0"
description = "MQTT bridge"
[project.entry-points."oa.modules"]
mqtt = "oa_mqtt.plugin:create_module"
""".strip()
                + "\n",
                encoding="utf-8",
            )
            broken_dir = repo_dir / "plugins" / "broken"
            broken_dir.mkdir(parents=True, exist_ok=True)
            return _Proc(stdout="")
        if cmd[:3] == ["git", "-C", str(repo_dir)] and cmd[3:5] == ["rev-parse", "HEAD"]:
            return _Proc(stdout="abc123\n")
        if cmd[:3] == ["git", "-C", str(repo_dir)] and cmd[3] == "fetch":
            return _Proc(stdout="")
        if cmd[:3] == ["git", "-C", str(repo_dir)] and cmd[3] in {"checkout", "reset"}:
            return _Proc(stdout="")
        raise AssertionError(f"unexpected command: {cmd}")

    monkeypatch.setattr("oa_core.store_repo.subprocess.run", fake_run)

    store = GitStore(
        repo_url="https://dev.example/oa-store.git",
        branch="main",
        cache_dir=cache_dir,
        refresh_ttl_s=300,
        install_mode="wheel",
        trust="head",
    )

    first = store.list_modules(refresh=False)
    assert first["count"] == 2
    assert first["modules"][0]["module_id"] == "broken"
    assert first["modules"][0]["installable"] is False
    assert first["modules"][1]["module_id"] == "mqtt"
    assert first["modules"][1]["installable"] is True

    calls_before_second = len(calls)
    second = store.list_modules(refresh=False)
    assert second["count"] == 2
    assert len(calls) == calls_before_second, "TTL cache should avoid git refresh"


def test_store_install_flow_wheel_mode_with_mocked_pip(monkeypatch, tmp_path: Path) -> None:
    store = GitStore(
        repo_url="https://dev.example/oa-store.git",
        branch="main",
        cache_dir=tmp_path / "store_cache",
        install_mode="wheel",
        trust="head",
    )

    pip_calls: list[list[str]] = []

    monkeypatch.setattr(store, "ensure_repo", lambda refresh=False: None)
    monkeypatch.setattr(store, "resolve_ref", lambda module_id, explicit_ref=None: "origin/main")
    monkeypatch.setattr(
        store,
        "module_metadata_at_ref",
        lambda module_id, ref: StoreModule(
            module_id=module_id,
            package_name="oa-mqtt",
            version="1.2.0",
            description="MQTT bridge",
            path=f"plugins/{module_id}",
            installable=True,
        ),
    )
    wheel_path = tmp_path / "store_cache" / "wheels" / "oa_mqtt-1.2.0-py3-none-any.whl"
    wheel_path.parent.mkdir(parents=True, exist_ok=True)
    wheel_path.write_bytes(b"wheel")
    monkeypatch.setattr(store, "build_wheel", lambda module_id, ref: wheel_path)
    monkeypatch.setattr(store, "_git", lambda args: "deadbeef\n")
    monkeypatch.setattr(store, "_run_pip", lambda args: pip_calls.append(list(args)) or "")

    result = store.install_module("mqtt", ref=None)
    assert result["module_id"] == "mqtt"
    assert result["version"] == "1.2.0"
    assert result["source_commit"] == "deadbeef"
    assert len(pip_calls) == 1
    assert pip_calls[0][:2] == ["install", "--upgrade"]


def test_store_pinned_vs_head_ref_resolution(monkeypatch, tmp_path: Path) -> None:
    pinned = GitStore(
        repo_url="https://dev.example/oa-store.git",
        branch="main",
        cache_dir=tmp_path / "pinned",
        trust="pinned",
    )
    monkeypatch.setattr(pinned, "ensure_repo", lambda refresh=False: None)
    monkeypatch.setattr(pinned, "_list_tags", lambda pattern: ["v1.2.0", "v1.3.0", "v0.9.0"])

    assert pinned.resolve_ref("mqtt", explicit_ref=None) == "v1.3.0"
    assert pinned.resolve_ref("mqtt", explicit_ref="v1.2.0") == "v1.2.0"
    with pytest.raises(RuntimeError, match="pinned trust requires tag or commit SHA"):
        pinned.resolve_ref("mqtt", explicit_ref="main")

    head = GitStore(
        repo_url="https://dev.example/oa-store.git",
        branch="dev",
        cache_dir=tmp_path / "head",
        trust="head",
    )
    monkeypatch.setattr(head, "ensure_repo", lambda refresh=False: None)
    assert head.resolve_ref("mqtt", explicit_ref=None) == "origin/dev"


def test_semver_compare_logic() -> None:
    assert is_newer_version("1.2.0", "1.3.0") is True
    assert is_newer_version("1.3.0", "1.3.0") is False
    assert is_newer_version("2.0.0", "1.9.9") is False
