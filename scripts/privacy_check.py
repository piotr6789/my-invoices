#!/usr/bin/env python3
"""Fail if files contain data that must never be committed (see CLAUDE.md section 7).

Checks:
  * forbidden paths (local data, backups, databases, env files, keys, the local denylist itself)
  * spreadsheet/CSV files outside ``backend/tests/fixtures`` (likely real invoices or exports)
  * content patterns: IBAN-like numbers, private keys, personal e-mail addresses,
    account-number-like values next to the word "account"/"konto"
  * a LOCAL, untracked denylist (``.privacy-denylist.local``, one term per line) for things
    that cannot be written in a tracked file, such as the owner's real holdings or names

Suppress a single line with the marker ``privacy-ignore``.
Usage: privacy_check.py [--staged | --since REF]   (default: every tracked/untracked file)
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

DENYLIST_FILE = ".privacy-denylist.local"
FIXTURES_PREFIX = "backend/tests/fixtures/"

FORBIDDEN_PATH_PATTERNS = [
    re.compile(r"(^|/)data/"),
    re.compile(r"(^|/)backups/"),
    re.compile(r"(^|/)imports/"),
    re.compile(r"(^|/)\.env($|\.(?!example$))"),
    re.compile(r"\.(sqlite3?|db|pem|key|p12|pfx)$"),
    re.compile(r"(^|/)\.privacy-denylist\.local$"),
]
EXPORT_SUFFIXES = (".csv", ".xlsx", ".xls", ".pdf")

ALLOWED_EMAIL_DOMAINS = ("example.com", "users.noreply.github.com", "noreply.github.com")
CONTENT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("IBAN-like number", re.compile(r"\b[A-Z]{2}\d{2}(?:\s?\d{4}){5,7}\b")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Polish bank account (NRB)", re.compile(r"(?<!\d)\d{2}(?:\s?\d{4}){6}(?!\d)")),
    ("NIP (tax id) next to 'NIP'", re.compile(r"(?i)\bNIP\b[^\n]{0,20}?(?<!\d)\d{10}(?!\d)")),
    ("NIP in dashed form", re.compile(r"(?<!\d)\d{3}-\d{3}-\d{2}-\d{2}(?!\d)")),
    ("PESEL next to 'PESEL'", re.compile(r"(?i)\bPESEL\b[^\n]{0,20}?(?<!\d)\d{11}(?!\d)")),
    ("KSeF number", re.compile(r"(?<!\d)\d{10}-\d{8}-[0-9A-F]{12}-[0-9A-F]{2}\b")),
    (
        "KSeF token assignment",
        re.compile(r"(?i)ksef[_ -]?token\s*[=:]\s*['\"]?[A-Za-z0-9|_-]{20,}"),
    ),
    (
        "account number next to 'account'/'konto'",
        re.compile(r"(?i)\b(account|konto|konta)\b[^\n]{0,20}?\b\d{6,}\b"),
    ),
]
EMAIL = re.compile(r"\b[\w.+-]+@([\w-]+(?:\.[\w-]+)+)\b")
IGNORE_MARKER = "privacy-ignore"


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    rule: str

    def __str__(self) -> str:
        location = self.path if self.line == 0 else f"{self.path}:{self.line}"
        return f"{location}: {self.rule}"


def load_denylist(root: Path) -> list[str]:
    path = root / DENYLIST_FILE
    if not path.exists():
        return []
    terms = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return [t.lower() for t in terms if t and not t.startswith("#")]


def check_path(path: str, denylist: list[str]) -> list[Violation]:
    found: list[Violation] = []
    if any(p.search(path) for p in FORBIDDEN_PATH_PATTERNS):
        found.append(Violation(path, 0, "forbidden path (local data, secrets or database)"))
    if path.lower().endswith(EXPORT_SUFFIXES) and not path.startswith(FIXTURES_PREFIX):
        found.append(Violation(path, 0, "spreadsheet/CSV outside tests fixtures (real export?)"))
    lowered = path.lower()
    found.extend(
        Violation(path, 0, "path contains a locally denylisted term")
        for term in denylist
        if term in lowered
    )
    return found


def check_content(path: str, text: str, denylist: list[str]) -> list[Violation]:
    found: list[Violation] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        for rule, pattern in CONTENT_RULES:
            if pattern.search(line):
                found.append(Violation(path, number, rule))
        for match in EMAIL.finditer(line):
            if not match.group(1).lower().endswith(ALLOWED_EMAIL_DOMAINS):
                found.append(Violation(path, number, "e-mail address"))
        lowered = line.lower()
        found.extend(
            Violation(path, number, "locally denylisted term")
            for term in denylist
            if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", lowered)
        )
    return found


def scan(root: Path, paths: list[str]) -> list[Violation]:
    denylist = load_denylist(root)
    violations: list[Violation] = []
    for rel in paths:
        violations.extend(check_path(rel, denylist))
        if rel == DENYLIST_FILE:
            continue  # never scan (or print) the contents of the local denylist itself
        file = root / rel
        if not file.is_file():
            continue
        try:
            text = file.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable: path rules above still applied
        violations.extend(check_content(rel, text, denylist))
    return violations


def _git(root: Path, *args: str) -> list[str]:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def select_paths(root: Path, argv: list[str]) -> list[str]:
    if "--staged" in argv:
        return _git(root, "diff", "--cached", "--name-only", "--diff-filter=ACMR")
    if "--since" in argv:
        ref = argv[argv.index("--since") + 1]
        return _git(root, "diff", "--name-only", "--diff-filter=ACMR", f"{ref}...HEAD")
    return _git(root, "ls-files", "--cached", "--others", "--exclude-standard")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel")[0])
    violations = scan(root, select_paths(root, argv))
    if violations:
        print("privacy check FAILED - sensitive data must not be committed:", file=sys.stderr)
        for violation in violations:
            print(f"  {violation}", file=sys.stderr)
        print(f"Suppress a false positive with the marker '{IGNORE_MARKER}'.", file=sys.stderr)
        return 1
    print("privacy check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
