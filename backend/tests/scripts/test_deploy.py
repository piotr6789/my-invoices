"""Control-flow tests for scripts/deploy.py using a fake Docker (no real containers)."""

import importlib.util
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "deploy.py"


def load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deploy_script", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["deploy_script"] = module
    spec.loader.exec_module(module)
    return module


deploy = load_module()


class FakeDocker:
    """Records every call and fails the ones whose first words match ``failing``."""

    def __init__(
        self,
        *,
        running: str | None = None,
        images: Sequence[str] = (),
        failing: Sequence[str] = (),
    ) -> None:
        self.running = running
        self.images = list(images)
        self.failing = list(failing)
        self.calls: list[list[str]] = []
        self.envs: list[Mapping[str, str]] = []

    def run(
        self, args: Sequence[str], env: Mapping[str, str] | None = None, cwd: Path | None = None
    ) -> "subprocess.CompletedProcess[str]":
        args = list(args)
        self.calls.append(args)
        self.envs.append(env or {})
        text = " ".join(args)
        code = 1 if any(f in text for f in self.failing) else 0
        out = ""
        if "ps -q app" in text and self.running:
            out = "container123\n"
        if args[:1] == ["inspect"] and self.running:
            out = f"{self.running}\n"
        if args[:2] == ["image", "ls"]:
            out = "\n".join(self.images)
        return subprocess.CompletedProcess(args, code, out, "boom" if code else "")

    def commands(self) -> list[str]:
        return [" ".join(c) for c in self.calls]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    (tmp_path / "data").mkdir()
    (tmp_path / ".env").write_text("MYINVOICES_ENV=prod\n")
    return tmp_path


def make(home: Path, docker: FakeDocker, version: str = "newsha") -> "deploy.Deployer":
    config = deploy.Config(repo_root=home, home=home, version=version)
    return deploy.Deployer(config, docker)


def test_success_builds_starts_and_removes_old_images(home: Path) -> None:
    docker = FakeDocker(
        running="myinvoices:oldsha",
        images=["myinvoices:newsha", "myinvoices:oldsha", "myinvoices:older"],
    )
    assert make(home, docker).deploy() == 0
    commands = docker.commands()
    assert any("compose" in c and " build" in c for c in commands)
    assert any("up -d --wait" in c for c in commands)
    assert "rmi myinvoices:oldsha" in commands
    assert "rmi myinvoices:older" in commands
    assert "rmi myinvoices:newsha" not in commands


def test_new_image_and_production_folder_are_passed_to_compose(home: Path) -> None:
    docker = FakeDocker()
    make(home, docker, version="abc123").deploy()
    build_env = next(e for c, e in zip(docker.calls, docker.envs, strict=True) if "build" in c)
    assert build_env["APP_IMAGE"] == "myinvoices:abc123"
    assert build_env["INVOICES_HOME"] == str(home)
    assert build_env["COMPOSE_PROJECT_NAME"] == "myinvoices"


def test_unhealthy_container_rolls_back_to_previous_image(home: Path) -> None:
    docker = FakeDocker(running="myinvoices:oldsha")
    # only the start of the NEW image fails; the rollback start (--no-build) must succeed
    original = docker.run

    def run(args, env=None, cwd=None):  # type: ignore[no-untyped-def]
        if "up" in args and env and env["APP_IMAGE"] == "myinvoices:newsha":
            docker.calls.append(list(args))
            docker.envs.append(env)
            return subprocess.CompletedProcess(args, 1, "", "unhealthy")
        return original(args, env, cwd)

    docker.run = run  # type: ignore[method-assign]
    assert make(home, docker).deploy() == 1
    commands = docker.commands()
    assert any("up -d --wait" in c and "--no-build" in c for c in commands)
    assert "rmi myinvoices:newsha" in commands
    assert "rmi myinvoices:oldsha" not in commands
    assert any(e.get("APP_IMAGE") == "myinvoices:oldsha" for e in docker.envs)


def test_failed_first_deploy_stops_the_stack(home: Path) -> None:
    docker = FakeDocker(failing=["up -d"])
    assert make(home, docker).deploy() == 1
    assert any(c.endswith(" down") for c in docker.commands())


def test_build_failure_never_removes_the_running_version(home: Path) -> None:
    docker = FakeDocker(running="myinvoices:oldsha", failing=[" build"])
    assert make(home, docker).deploy() == 1
    assert "rmi myinvoices:oldsha" not in docker.commands()


def test_missing_production_folder_content_aborts_before_docker(tmp_path: Path) -> None:
    docker = FakeDocker()
    assert make(tmp_path, docker).deploy() == 1
    assert docker.calls == []


def test_backup_archives_data_and_keeps_only_the_newest(home: Path) -> None:
    (home / "data" / "invoices.sqlite").write_text("x")
    docker = FakeDocker()
    deployer = deploy.Deployer(
        deploy.Config(repo_root=home, home=home, version="v", backups_to_keep=2), docker
    )
    for _ in range(4):
        deployer.backup_data()
    assert len(list((home / "backups").glob("data-*.tar.gz"))) == 2


def test_empty_data_dir_skips_backup(home: Path) -> None:
    assert make(home, FakeDocker()).backup_data() is None


def test_main_requires_invoices_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INVOICES_HOME", raising=False)
    assert deploy.main() == 1


def test_resolve_version_prefers_explicit_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("APP_VERSION", "v9")
    assert deploy.resolve_version(tmp_path) == "v9"


def test_compose_mounts_only_the_data_subfolder_so_backups_cover_the_database() -> None:
    compose = (SCRIPT.parent.parent / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "${INVOICES_HOME:-..}/data:/app/data" in compose
    assert "${INVOICES_HOME:-..}/.env" in compose
