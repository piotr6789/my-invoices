"""Data exports: the report as PDF and the invoices and cost invoices as CSV (Excel friendly)."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import Response

from myinvoices.db.repositories import CostRepository, InvoiceFilter, InvoiceRepository
from myinvoices.domain.invoice import InvoiceStatus
from myinvoices.domain.money import Money
from myinvoices.pdf.report_pdf import render_year_report_pdf
from myinvoices.services.reports import ReportService
from myinvoices.web.deps import DbSession, Now, Today

router = APIRouter(include_in_schema=False)

YearParam = Annotated[int | None, Query(ge=2000, le=2100)]


def _plain(money: Money) -> str:
    return format(money.amount, "f").replace(".", ",")


def _csv(name: str, header: list[str], rows: Iterable[list[str]]) -> Response:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return Response(
        content="﻿" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/reports/export.pdf")
def export_report_pdf(
    session: DbSession, now: Now, today: Today, year: YearParam = None
) -> Response:
    chosen = year or today.year
    report = ReportService(session, lambda: now).year(chosen)
    return Response(
        render_year_report_pdf(report),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="raport-{chosen}.pdf"'},
    )


@router.get("/export/invoices.csv")
def export_invoices(session: DbSession, today: Today, year: YearParam = None) -> Response:
    """Issued sales invoices (drafts are not part of the books)."""
    chosen = year or today.year
    rows: list[list[str]] = []
    for record in InvoiceRepository(session).search(InvoiceFilter(status=InvoiceStatus.ISSUED)):
        invoice = record.invoice
        if invoice.issue_date.year != chosen:
            continue
        totals = invoice.totals
        rows.append(
            [
                str(invoice.number),
                invoice.issue_date.isoformat(),
                invoice.sale_date.isoformat(),
                invoice.due_date.isoformat(),
                invoice.contractor.name,
                invoice.contractor.nip.digits,
                _plain(totals.net),
                _plain(totals.vat),
                _plain(totals.gross),
                invoice.ksef_number or "",
                record.ksef.state,
            ]
        )
    return _csv(
        f"faktury-sprzedazy-{chosen}.csv",
        [
            "Numer",
            "Data wystawienia",
            "Data sprzedaży",
            "Termin płatności",
            "Nabywca",
            "NIP nabywcy",
            "Netto",
            "VAT",
            "Brutto",
            "Numer KSeF",
            "Stan KSeF",
        ],
        rows,
    )


@router.get("/export/costs.csv")
def export_costs(session: DbSession, today: Today, year: YearParam = None) -> Response:
    """Cost invoices fetched from KSeF, by the year of their accounting month."""
    chosen = year or today.year
    rows = [
        [
            record.cost.number,
            record.cost.issue_date.isoformat(),
            (record.cost.acquired_on or record.cost.issue_date).isoformat(),
            record.cost.seller_name,
            record.cost.seller_nip,
            _plain(record.cost.net),
            _plain(record.cost.vat),
            _plain(record.cost.gross),
            format(
                record.deduction_override
                if record.deduction_override is not None
                else record.cost.deduction_percent,
                "f",
            ),
            record.cost.ksef_number,
            "tak" if record.included_in_revision is not None else "nie",
        ]
        for record in CostRepository(session).all()
        if (record.cost.acquired_on or record.cost.issue_date).year == chosen
    ]
    return _csv(
        f"faktury-kosztowe-{chosen}.csv",
        [
            "Numer",
            "Data wystawienia",
            "Data wpływu",
            "Sprzedawca",
            "NIP sprzedawcy",
            "Netto",
            "VAT",
            "Brutto",
            "Odliczenie VAT %",
            "Numer KSeF",
            "Zaksięgowana",
        ],
        rows,
    )
