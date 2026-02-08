"""Git-backed OA module store."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging.version import Version, InvalidVersion

from .utils import atomic_write_json, ensure_dir

LOG = logging.getLogger("oa.store")


@dataclass(frozen=True)
class StoreModule:
    module_id: str
    package_name: str
    version: str
    description: str
    path: str
    installable: bool


def is_newer_version(current_version: str, candidate_version: str) -> bool:
    try:
        return Version(candidate_version) > Version(current_version)
    except InvalidVersion:
        return str(candidate_version) != str(current_version)


class GitStore:
    def __init__(
        self,
        *,
        repo_url: str,
        branch: str = "main",
        cache_dir: Path,
        refresh_ttl_s: int = 300,
        install_mode: str = "wheel",
        trust: str = "pinned",
    ) -> None:
        self.repo_url = str(repo_url or "").strip()
        self.branch = str(branch or "main").strip() or "main"
        self.cache_dir = cache_dir
        self.refresh_ttl_s = max(0, int(refresh_ttl_s))
        self.install_mode = str(install_mode or "wheel").strip().lower()
        self.trust = str(trust or "pinned").strip().lower()
        self.repo_dir = self.cache_dir / "repo"
        self.wheels_dir = self.cache_dir / "wheels"
        self.meta_path = self.cache_dir / "store.meta.json"
        ensure_dir(self.cache_dir)
        ensure_dir(self.wheels_dir)
        if self.install_mode not in {"wheel", "pip-git"}:
            raise RuntimeError(f"invalid store.install_mode: {self.install_mode}")
        if self.trust not in {"pinned", "head"}:
            raise RuntimeError(f"invalid store.trust: {self.trust}")

    def list_modules(self, *, refresh: bool = False) -> dict[str, Any]:
        self.ensure_repo(refresh=refresh)
        modules = self.scan_repo_modules()
        return {
            "repo_url": self.repo_url,
            "branch": self.branch,
            "modules": [
                {
                    "module_id": item.module_id,
                    "version": item.version,
                    "description": item.description,
                    "path": item.path,
                    "installable": item.installable,
                    "package_name": item.package_name,
                }
                for item in modules
            ],
            "count": len(modules),
        }

    def install_module(self, module_id: str, *, ref: str | None = None) -> dict[str, Any]:
        self.ensure_repo(refresh=False)
        ref_to_use = self.resolve_ref(module_id, explicit_ref=ref)
        metadata = self.module_metadata_at_ref(module_id, ref_to_use)
        if self.install_mode == "wheel":
            wheel_path = self.build_wheel(module_id, ref_to_use)
            self._run_pip(["install", "--upgrade", str(wheel_path)])
        else:
            spec = f"git+{self.repo_url}@{ref_to_use}#subdirectory=plugins/{module_id}"
            self._run_pip(["install", "--upgrade", spec])
        source_commit = self._git(["rev-parse", ref_to_use]).strip()
        return {
            "module_id": module_id,
            "package_name": metadata.package_name,
            "version": metadata.version,
            "description": metadata.description,
            "source_ref": ref_to_use,
            "source_commit": source_commit,
            "install_mode": self.install_mode,
        }

    def upgrade_module(self, module_id: str, current_version: str) -> dict[str, Any]:
        self.ensure_repo(refresh=False)
        ref_to_use = self.resolve_ref(module_id, explicit_ref=None)
        metadata = self.module_metadata_at_ref(module_id, ref_to_use)
        if not is_newer_version(str(current_version), str(metadata.version)):
            return {
                "module_id": module_id,
                "updated": False,
                "installed_version": str(current_version),
                "store_version": metadata.version,
                "source_ref": ref_to_use,
            }
        installed = self.install_module(module_id, ref=ref_to_use)
        return {
            "module_id": module_id,
            "updated": True,
            "from_version": str(current_version),
            "to_version": metadata.version,
            "source_ref": ref_to_use,
            "install": installed,
        }

    def remove_module(self, package_name: str) -> None:
        pkg = str(package_name or "").strip()
        if not pkg:
            raise RuntimeError("package_name is required for store remove")
        self._run_pip(["uninstall", "-y", pkg])

    def ensure_repo(self, *, refresh: bool = False) -> None:
        if not self.repo_url:
            raise RuntimeError("store.repo_url is not configured")
        if refresh or self._should_refresh():
            self._refresh_repo()

    def scan_repo_modules(self) -> list[StoreModule]:
        plugins_root = self.repo_dir / "plugins"
        if not plugins_root.exists():
            return []
        out: list[StoreModule] = []
        for child in sorted([item for item in plugins_root.iterdir() if item.is_dir()], key=lambda p: p.name):
            module_id = child.name
            pyproject_path = child / "pyproject.toml"
            if not pyproject_path.exists():
                out.append(
                    StoreModule(
                        module_id=module_id,
                        package_name=module_id,
                        version="0.0.0",
                        description="missing pyproject.toml",
                        path=str(Path("plugins") / module_id),
                        installable=False,
                    )
                )
                continue
            parsed = self._parse_pyproject(pyproject_path.read_text(encoding="utf-8"), module_id)
            out.append(
                StoreModule(
                    module_id=module_id,
                    package_name=parsed.package_name,
                    version=parsed.version,
                    description=parsed.description,
                    path=str(Path("plugins") / module_id),
                    installable=parsed.installable,
                )
            )
        return out

    def resolve_ref(self, module_id: str, *, explicit_ref: str | None) -> str:
        del module_id
        self.ensure_repo(refresh=False)
        if self.trust == "head":
            if explicit_ref:
                return str(explicit_ref).strip()
            return f"origin/{self.branch}"

        # pinned mode: explicit ref must be tag or commit sha. default is latest semver tag.
        if explicit_ref:
            ref = str(explicit_ref).strip()
            if self._is_commit_sha(ref) or ref in set(self._list_tags("*")):
                return ref
            raise RuntimeError(f"pinned trust requires tag or commit SHA, got: {ref}")

        tags = self._list_tags("v*")
        if not tags:
            raise RuntimeError("pinned trust requires tags, but no v* tags were found")
        ranked = sorted(tags, key=self._tag_sort_key, reverse=True)
        return ranked[0]

    def module_metadata_at_ref(self, module_id: str, ref: str) -> StoreModule:
        rel = f"plugins/{module_id}/pyproject.toml"
        text = self._git(["show", f"{ref}:{rel}"])
        parsed = self._parse_pyproject(text, module_id)
        return StoreModule(
            module_id=module_id,
            package_name=parsed.package_name,
            version=parsed.version,
            description=parsed.description,
            path=str(Path("plugins") / module_id),
            installable=parsed.installable,
        )

    def build_wheel(self, module_id: str, ref: str) -> Path:
        self.ensure_repo(refresh=False)
        before = {item.name for item in self.wheels_dir.glob("*.whl")}
        self._git(["checkout", "--detach", ref])
        try:
            plugin_dir = self.repo_dir / "plugins" / module_id
            if not plugin_dir.exists():
                raise RuntimeError(f"module path not found at ref {ref}: plugins/{module_id}")
            self._run_pip(["wheel", str(plugin_dir), "-w", str(self.wheels_dir), "--no-deps"])
        finally:
            self._git(["checkout", self.branch])
            self._git(["reset", "--hard", f"origin/{self.branch}"])

        created = [item for item in self.wheels_dir.glob("*.whl") if item.name not in before]
        if not created:
            all_wheels = sorted(self.wheels_dir.glob("*.whl"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not all_wheels:
                raise RuntimeError(f"wheel build produced no wheel for module {module_id}")
            return all_wheels[0]
        created.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return created[0]

    def _should_refresh(self) -> bool:
        if not (self.repo_dir / ".git").exists():
            return True
        if not self.meta_path.exists():
            return True
        try:
            payload = json.loads(self.meta_path.read_text(encoding="utf-8"))
            last_refresh_ts = float(payload.get("last_refresh_ts", 0.0))
        except Exception:
            return True
        return (time.time() - last_refresh_ts) > float(self.refresh_ttl_s)

    def _refresh_repo(self) -> None:
        if (self.repo_dir / ".git").exists():
            self._git(["fetch", "--tags", "origin"])
            self._git(["fetch", "origin", self.branch])
            self._git(["checkout", self.branch])
            self._git(["reset", "--hard", f"origin/{self.branch}"])
        else:
            if self.repo_dir.exists():
                shutil.rmtree(self.repo_dir)
            ensure_dir(self.cache_dir)
            self._run_cmd(["git", "clone", "--branch", self.branch, self.repo_url, str(self.repo_dir)])
            self._git(["fetch", "--tags", "origin"])

        head = self._git(["rev-parse", "HEAD"]).strip()
        atomic_write_json(
            self.meta_path,
            {
                "repo_url": self.repo_url,
                "branch": self.branch,
                "head": head,
                "last_refresh_ts": float(time.time()),
            },
        )

    def _list_tags(self, pattern: str) -> list[str]:
        raw = self._git(["tag", "-l", pattern])
        return [line.strip() for line in raw.splitlines() if line.strip()]

    @staticmethod
    def _is_commit_sha(value: str) -> bool:
        return bool(re.fullmatch(r"[0-9a-fA-F]{7,40}", value or ""))

    @staticmethod
    def _tag_sort_key(tag: str) -> tuple[int, Version | str]:
        candidate = str(tag).strip()
        if candidate.startswith("v"):
            candidate = candidate[1:]
        try:
            return (1, Version(candidate))
        except InvalidVersion:
            return (0, candidate)

    def _git(self, args: list[str]) -> str:
        return self._run_cmd(["git", "-C", str(self.repo_dir), *args])

    def _run_pip(self, args: list[str]) -> str:
        return self._run_cmd([sys.executable, "-m", "pip", *args])

    @staticmethod
    def _run_cmd(cmd: list[str]) -> str:
        proc = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if proc.returncode != 0:
            details = proc.stderr.strip() or proc.stdout.strip() or "unknown command error"
            raise RuntimeError(f"command failed: {' '.join(cmd)}: {details}")
        return proc.stdout

    @staticmethod
    def _parse_pyproject(content: str, module_id: str) -> StoreModule:
        try:
            payload = tomllib.loads(content)
        except Exception as exc:
            return StoreModule(
                module_id=module_id,
                package_name=module_id,
                version="0.0.0",
                description=f"invalid pyproject: {exc}",
                path=str(Path("plugins") / module_id),
                installable=False,
            )

        project = payload.get("project") if isinstance(payload, dict) else {}
        if not isinstance(project, dict):
            project = {}
        name = str(project.get("name") or module_id)
        version = str(project.get("version") or "0.0.0")
        description = str(project.get("description") or "")
        entry_points = project.get("entry-points") if isinstance(project, dict) else {}
        oa_group = {}
        if isinstance(entry_points, dict):
            oa_group = entry_points.get("oa.modules")
        installable = isinstance(oa_group, dict) and module_id in oa_group

        return StoreModule(
            module_id=module_id,
            package_name=name,
            version=version,
            description=description,
            path=str(Path("plugins") / module_id),
            installable=bool(installable),
        )
