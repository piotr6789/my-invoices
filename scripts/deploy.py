#!/usr/bin/env python3
"""Health-gated deployment of the app on the local Docker host (ADR-0002).

Steps:
  1. back up the production data directory (keeps the newest N archives)
  2. build the new image, tagged with the version (git SHA by default)
  3. start it and wait for the container healthcheck (``/ready``)
  4. success -> delete older images of this app, keep only the running one
     failure -> roll back to the previous image (or stop), delete the failed image, exit 1

Used by the GitHub Actions deploy workflow (self-hosted runner) and by ``make deploy``.
Only the standard library is used, so it runs on the runner without any setup. The Docker
calls go through ``Docker`` so the control flow can be tested with a fake (see
``backend/tests/scripts/test_deploy.py``).

Environment:
  INVOICES_HOME   required; production folder holding ``.env`` and ``data/``
  APP_VERSION     optional; image tag (default: short git SHA)
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

IMAGE_REPO = "myinvoices"
COMPOSE_FILE = "deploy/docker-compose.yml"
PROJECT = "myinvoices"
PORT = "8000"


def log(message: str) -> None:
    print(f"[deploy] {message}", flush=True)


@dataclass(frozen=True)
class Config:
    repo_root: Path
    home: Path
    version: str
    backups_to_keep: int = 5
    health_timeout: int = 120

    @property
    def new_image(self) -> str:
        return f"{IMAGE_REPO}:{self.version}"


class DeployError(RuntimeError):
    """A step failed and the deployment must be rolled back."""


class Docker:
    """Thin wrapper over the docker CLI; replaced by a fake in tests."""

    def run(
        self, args: Sequence[str], env: Mapping[str, str] | None = None, cwd: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            ["docker", *args],  # noqa: S607
            env={**os.environ, **(env or {})},
            cwd=cwd,
            text=True,
            capture_output=True,
            check=False,
        )


@dataclass
class Deployer:
    config: Config
    docker: Docker
    events: list[str] = field(default_factory=list)

    # -- helpers -------------------------------------------------------------------------------
    def _env(self, image: str) -> dict[str, str]:
        return {
            "INVOICES_HOME": str(self.config.home),
            "COMPOSE_PROJECT_NAME": PROJECT,
            "MYINVOICES_PORT": PORT,
            "APP_IMAGE": image,
            "APP_VERSION": image.split(":")[-1],
        }

    def _compose(self, image: str, *args: str) -> subprocess.CompletedProcess[str]:
        return self.docker.run(
            ["compose", "-f", COMPOSE_FILE, *args], env=self._env(image), cwd=self.config.repo_root
        )

    def _note(self, event: str) -> None:
        self.events.append(event)
        log(event)

    # -- steps ---------------------------------------------------------------------------------
    def check_home(self) -> None:
        home = self.config.home
        if not (home / ".env").is_file() or not (home / "data").is_dir():
            raise DeployError(f"{home} must contain .env and data/")

    def backup_data(self) -> Path | None:
        data = self.config.home / "data"
        entries = [p for p in data.iterdir() if p.name != ".gitkeep"]
        if not entries:
            self._note("no data yet, skipping backup")
            return None
        backups = self.config.home / "backups"
        backups.mkdir(exist_ok=True)
        archive = backups / f"data-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.tar.gz"  # noqa: DTZ005
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(data, arcname="data")
        self._note(f"backup written to {archive.name}")
        old = sorted(backups.glob("data-*.tar.gz"), reverse=True)[self.config.backups_to_keep :]
        for path in old:
            path.unlink()
        return archive

    def running_image(self) -> str | None:
        ids = self._compose(self.config.new_image, "ps", "-q", "app")
        container = ids.stdout.strip().splitlines()[0] if ids.returncode == 0 and ids.stdout else ""
        if not container:
            return None
        result = self.docker.run(["inspect", "--format", "{{.Config.Image}}", container])
        image = result.stdout.strip()
        return image if result.returncode == 0 and image else None

    def start(self, image: str, *, build: bool) -> None:
        if build:
            built = self._compose(image, "build")
            if built.returncode != 0:
                raise DeployError(f"build failed: {built.stderr.strip()[-500:]}")
        args = ["up", "-d", "--wait", "--wait-timeout", str(self.config.health_timeout)]
        if not build:
            args.append("--no-build")
        started = self._compose(image, *args)
        if started.returncode != 0:
            raise DeployError(f"container did not become healthy: {started.stderr.strip()[-500:]}")

    def remove_images_except(self, keep: str) -> None:
        listing = self.docker.run(
            ["image", "ls", IMAGE_REPO, "--format", "{{.Repository}}:{{.Tag}}"]
        )
        for image in listing.stdout.split():
            if image != keep:
                self._note(f"removing image {image}")
                self.docker.run(["rmi", image])
        # untagged build leftovers of this app only, never other projects' images
        self.docker.run(
            [
                "image",
                "prune",
                "-f",
                "--filter",
                f"label=org.opencontainers.image.title={IMAGE_REPO}",
            ]
        )

    def roll_back(self, previous: str | None) -> None:
        if previous and previous != self.config.new_image:
            self._note(f"rolling back to {previous}")
            try:
                self.start(previous, build=False)
            except DeployError as error:
                self._note(f"rollback failed too: {error}")
            self.docker.run(["rmi", self.config.new_image])
        else:
            self._note("no previous version to roll back to, stopping the stack")
            self._compose(self.config.new_image, "down")

    # -- orchestration -------------------------------------------------------------------------
    def deploy(self) -> int:
        try:
            self.check_home()
            previous = self.running_image()
            self._note(f"deploying {self.config.new_image} (previous: {previous or 'none'})")
            self.backup_data()
        except DeployError as error:
            log(f"aborted before touching the running app: {error}")
            return 1
        try:
            self.start(self.config.new_image, build=True)
        except DeployError as error:
            log(f"FAILED: {error}")
            self.roll_back(previous)
            return 1
        self.remove_images_except(self.config.new_image)
        self._note(f"deployed {self.config.new_image}")
        return 0


def resolve_version(repo_root: Path) -> str:
    explicit = os.environ.get("APP_VERSION")
    if explicit:
        return explicit
    git = shutil.which("git") or "git"
    result = subprocess.run(  # noqa: S603
        [git, "rev-parse", "--short=12", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def main() -> int:
    home = os.environ.get("INVOICES_HOME")
    if not home:
        log("INVOICES_HOME is not set (production folder with .env and data/)")
        return 1
    repo_root = Path(__file__).resolve().parents[1]
    config = Config(repo_root=repo_root, home=Path(home), version=resolve_version(repo_root))
    return Deployer(config, Docker()).deploy()


if __name__ == "__main__":
    sys.exit(main())
