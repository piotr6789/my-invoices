"""Guards the self-hosted runner: it must only ever run code that was merged to ``main``."""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[3] / ".github" / "workflows"
RISKY_TRIGGERS = ("pull_request", "pull_request_target", "issue_comment", "workflow_run")


def workflow_files() -> list[Path]:
    return sorted(WORKFLOWS.glob("*.yml"))


def test_workflows_exist() -> None:
    assert workflow_files()


@pytest.mark.parametrize("path", workflow_files(), ids=lambda p: p.name)
def test_self_hosted_runner_never_runs_untrusted_triggers(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "self-hosted" not in text:
        return
    on_block = text.split("jobs:", 1)[0]
    for trigger in RISKY_TRIGGERS:
        assert not re.search(rf"^\s*{trigger}\s*:", on_block, re.MULTILINE), (
            f"{path.name} uses the self-hosted runner and the {trigger} trigger"
        )


def test_deploy_is_limited_to_main() -> None:
    text = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
    assert "github.ref == 'refs/heads/main'" in text
    assert "github.repository ==" in text
