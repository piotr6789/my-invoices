#!/usr/bin/env python3
"""Scan the WHOLE git history (every ref, every added line, every commit message) for data that
must not become public, using the same rules as ``privacy_check.py``.

``privacy_check.py`` only sees the current tree. A secret that was committed once and deleted later
is still in history, so this audit runs before the repository is made public. Findings never print
the matched text, only commit, path, line and rule.

Reviewed false positives (placeholder values, bot sign-offs) are listed in
``history_audit.allow`` as ``<commit prefix>: <finding>`` lines. Real personal e-mail addresses in
commit metadata are reported as a warning (they are fixed by publishing a fresh history with the
GitHub noreply identity); ``--strict`` turns that warning into a failure.

Usage: history_audit.py [--strict] [--refs REF ...]   (default: --all)
Exit code 1 when anything was found.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from privacy_check import (
    ALLOWED_EMAIL_DOMAINS,
    EMAIL,
    check_content,
    check_path,
    load_denylist,
)

COMMIT = re.compile(r"^commit ([0-9a-f]{40})$")
FILE = re.compile(r"^\+\+\+ b/(.+)$")
SEPARATOR = "\x1f"


ALLOW_FILE = Path(__file__).with_name("history_audit.allow")
METADATA_EMAIL = "e-mail is a real address"


def load_allowed() -> list[str]:
    if not ALLOW_FILE.exists():
        return []
    lines = (line.strip() for line in ALLOW_FILE.read_text(encoding="utf-8").splitlines())
    return [line for line in lines if line and not line.startswith("#")]


def git(root: Path, *args: str) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def audit_metadata(root: Path, refs: list[str]) -> list[str]:
    """Author and committer e-mails and commit messages."""
    out = git(root, "log", *refs, f"--format=%H{SEPARATOR}%ae{SEPARATOR}%ce{SEPARATOR}%B{SEPARATOR}%x00")
    denylist = load_denylist(root)
    findings: list[str] = []
    for entry in out.split("\x00"):
        parts = entry.strip("\n").split(SEPARATOR)
        if len(parts) < 4:
            continue
        sha, author, committer, message = parts[0], parts[1], parts[2], parts[3]
        for who, email in (("author", author), ("committer", committer)):
            domain = email.split("@")[-1].lower()
            if email and not domain.endswith(ALLOWED_EMAIL_DOMAINS):
                findings.append(f"{sha[:10]}: {who} e-mail is a real address (use the noreply one)")
        for violation in check_content("<commit message>", message, denylist):
            findings.append(f"{sha[:10]}: message: {violation.rule}")
        if re.search(r"(?im)^co-authored-by:", message):
            findings.append(f"{sha[:10]}: message has a Co-Authored-By trailer")
        for match in EMAIL.finditer(message):
            if not match.group(1).lower().endswith(ALLOWED_EMAIL_DOMAINS):
                findings.append(f"{sha[:10]}: message contains an e-mail address")
    return findings


def audit_diffs(root: Path, refs: list[str]) -> list[str]:
    denylist = load_denylist(root)
    diff = git(root, "log", *refs, "-p", "--no-color", "--format=commit %H", "--diff-filter=AM")
    findings: set[str] = set()
    sha, path = "", ""
    seen_paths: set[tuple[str, str]] = set()
    for line in diff.splitlines():
        if (match := COMMIT.match(line)) is not None:
            sha, path = match.group(1)[:10], ""
        elif (match := FILE.match(line)) is not None:
            path = match.group(1)
            if (sha, path) not in seen_paths:
                seen_paths.add((sha, path))
                findings.update(f"{sha}: {v}" for v in check_path(path, denylist))
        elif line.startswith("+") and not line.startswith("+++") and path:
            for violation in check_content(path, line[1:], denylist):
                findings.add(f"{sha}: {violation.path}: {violation.rule}")
    return sorted(findings)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    refs = argv[argv.index("--refs") + 1 :] if "--refs" in argv else ["--all"]
    allowed = load_allowed()
    findings = [
        f
        for f in audit_metadata(root, refs) + audit_diffs(root, refs)
        if not any(f.startswith(a) or a in f for a in allowed)
    ]
    emails = [f for f in findings if METADATA_EMAIL in f]
    content = [f for f in findings if METADATA_EMAIL not in f]
    commits = git(root, "rev-list", "--count", *refs).strip()
    if emails:
        print(
            f"warning: {len(emails)} author/committer entries use a real e-mail address; publish "
            "from a fresh history with the GitHub noreply identity",
            file=sys.stderr,
        )
    if content or (emails and "--strict" in argv):
        print(f"history audit FAILED ({commits} commits scanned):", file=sys.stderr)
        for finding in content + (emails if "--strict" in argv else []):
            print(f"  {finding}", file=sys.stderr)
        return 1
    print(f"history audit passed ({commits} commits scanned, no sensitive content)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
