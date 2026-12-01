#!/usr/bin/env python3
"""Read-only probe of a real KSeF environment: authenticate with the owner's token and download
purchase invoices. It NEVER sends anything and prints only anonymized statistics (counts, result of
parsing, VAT rate labels): no names, NIPs, numbers or amounts reach the terminal or any file.

Usage (from ``backend/``)::

    uv run python ../scripts/ksef_probe.py --env prod --nip <NIP> --since 2026-11-01 \\
        [--env-file ../.env] [--compare-dir <folder with <KSeF number>.xml files>]

The token is read from ``MYINVOICES_KSEF_TOKEN`` in the environment or in ``--env-file``.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from myinvoices.integrations.ksef.client import KsefError
from myinvoices.integrations.ksef.fa3_parser import Fa3ParseError, parse_fa3, to_cost_invoice
from myinvoices.integrations.ksef.http_client import HttpKsefClient
from myinvoices.integrations.ksef.xsd import validate_fa3


def read_token(env_file: Path | None) -> str:
    token = os.environ.get("MYINVOICES_KSEF_TOKEN")
    if not token and env_file and env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "MYINVOICES_KSEF_TOKEN":
                token = value.strip().strip("\"'")
    if not token:
        sys.exit("MYINVOICES_KSEF_TOKEN not found")
    return token


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", choices=["test", "demo", "prod"], required=True)
    parser.add_argument("--nip", required=True)
    parser.add_argument("--since", required=True, help="YYYY-MM-DD (UTC)")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--compare-dir", type=Path)
    args = parser.parse_args()

    client = HttpKsefClient(
        args.env, args.nip, read_token(args.env_file), allow_send=False, min_interval=0.5
    )
    since = datetime.fromisoformat(args.since).replace(tzinfo=UTC)
    try:
        result = client.fetch_purchase_invoices(since)
    except KsefError as error:
        print(f"FETCH FAILED: {error}")
        return 1

    labels: Counter[str] = Counter()
    problems: Counter[str] = Counter()
    parsed_ok = schema_ok = 0
    months: Counter[str] = Counter()
    for received in result.invoices:
        months[f"{received.acquired_at:%Y-%m}"] += 1
        if not validate_fa3(received.xml):
            schema_ok += 1
        try:
            cost = to_cost_invoice(parse_fa3(received.xml), received.ksef_number)
        except (Fa3ParseError, ValueError) as error:
            problems[str(error).split(":")[0][:60]] += 1
            continue
        parsed_ok += 1
        labels.update(g.label for g in cost.groups)

    total = len(result.invoices)
    print(f"environment: {args.env} (read-only, nothing was sent)")
    print(f"downloaded invoices: {total}")
    print(f"valid against the official FA(3) schema: {schema_ok}/{total}")
    print(f"parsed into cost invoices: {parsed_ok}/{total}")
    print(f"by month of receipt: {dict(sorted(months.items()))}")
    print(f"VAT groups seen: {dict(labels)}")
    print(f"parse problems (anonymized): {dict(problems)}")
    print(f"high water mark returned: {result.high_water_mark is not None}")
    if args.compare_dir:
        expected = {p.stem for p in args.compare_dir.glob("*.xml")}
        got = {i.ksef_number for i in result.invoices}
        print(f"sample files in the folder: {len(expected)}; found in KSeF: {len(expected & got)}")
        same = sum(
            1
            for i in result.invoices
            if (args.compare_dir / f"{i.ksef_number}.xml").is_file()
            and (args.compare_dir / f"{i.ksef_number}.xml").read_bytes() == i.xml
        )
        print(f"byte-identical to the downloaded samples: {same}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
