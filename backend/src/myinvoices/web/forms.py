"""Parsing and formatting of HTML form input for the invoice editor.

The editor keeps what the user typed as text (so a failed save re-renders exactly the input) and
only converts it to ``Decimal`` and dates when it is saved or its totals are previewed.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from myinvoices.domain.invoice import DEFAULT_VAT_METHOD, InvoiceLine, InvoiceTotals, compute_totals
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.vat import VAT_23, VAT_RATES
from myinvoices.services.invoicing import InvoiceInput, LineInput

_NON_NUMBER = re.compile(r"[^\d,.\-]")
MAX_LINES = 50


def parse_decimal(text: str) -> Decimal:
    """Lenient parser for typed numbers: ``1 234,5`` and ``1234.5`` both work; garbage is 0."""
    cleaned = _NON_NUMBER.sub("", "".join(text.split())).replace(",", ".")
    try:
        return Decimal(cleaned)
    except ArithmeticError:
        return Decimal(0)


def parse_decimal_strict(text: str) -> Decimal | None:
    """Like :func:`parse_decimal` but ``None`` for anything that is not a number."""
    cleaned = "".join(text.split()).replace(",", ".")
    if not re.fullmatch(r"-?\d+(\.\d+)?", cleaned):
        return None
    return Decimal(cleaned)


def format_quantity(value: Decimal) -> str:
    """``168`` -> ``168``, ``7.50`` -> ``7,5`` (no trailing zeros, Polish decimal comma)."""
    text = format(value.normalize(), "f")
    return text.replace(".", ",")


def format_price(value: Decimal) -> str:
    """``120`` -> ``120,00`` (two decimals, Polish decimal comma, no thousands separator)."""
    return format(value.quantize(Decimal("0.01")), "f").replace(".", ",")


@dataclass(slots=True)
class LineRow:
    """One editor row, exactly as typed."""

    name: str = ""
    quantity: str = "1"
    unit: str = ""
    price: str = "0,00"
    vat: str = "23%"
    rate: str = ""  # lump-sum income tax rate in percent; "" = the default from the settings


def rows_from_input(data: InvoiceInput) -> list[LineRow]:
    return [
        LineRow(
            ln.name,
            format_quantity(ln.quantity),
            ln.unit,
            format_price(ln.unit_net),
            ln.vat_label,
            "" if ln.income_tax_rate is None else format(ln.income_tax_rate.normalize(), "f"),
        )
        for ln in data.lines
    ]


def rows_from_form(form: Mapping[str, str]) -> list[LineRow]:
    rows: list[LineRow] = []
    for index in range(MAX_LINES):
        if f"name_{index}" not in form:
            break
        rows.append(
            LineRow(
                form.get(f"name_{index}", ""),
                form.get(f"qty_{index}", ""),
                form.get(f"unit_{index}", ""),
                form.get(f"price_{index}", ""),
                form.get(f"vat_{index}", "23%"),
                form.get(f"rate_{index}", ""),
            )
        )
    return rows


def totals_from_rows(rows: list[LineRow]) -> InvoiceTotals:
    """Live preview through the real domain math; rows that are not valid yet are skipped."""
    lines: list[InvoiceLine] = []
    for row in rows:
        quantity, price = parse_decimal(row.quantity), parse_decimal(row.price)
        if quantity > 0 and price >= 0:
            lines.append(
                InvoiceLine(
                    row.name or "-",
                    quantity,
                    row.unit,
                    Money(price, Currency.PLN),
                    VAT_RATES.get(row.vat, VAT_23),
                )
            )
    return compute_totals(lines, DEFAULT_VAT_METHOD)


@dataclass(slots=True)
class ParsedInvoiceForm:
    rows: list[LineRow]
    data: InvoiceInput | None
    errors: list[str] = field(default_factory=list)
    issue_date: str = ""
    sale_date: str = ""
    term: str = "14"
    contractor_id: str = ""


def _parse_date(text: str, label: str, errors: list[str]) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        errors.append(f"{label}: podaj poprawną datę")
        return None


INCOME_TAX_RATES = ("17", "15", "14", "12.5", "12", "10", "8.5", "5.5", "3", "2")


def _parse_income_rate(text: str) -> tuple[bool, Decimal | None]:
    """(valid, rate): empty means the default (None); only statutory rates are valid."""
    value = text.strip().replace(",", ".")
    if not value:
        return True, None
    return (True, Decimal(value)) if value in INCOME_TAX_RATES else (False, None)


def parse_invoice_form(form: Mapping[str, str]) -> ParsedInvoiceForm:
    """Strictly parse a submitted editor; ``data`` is None when anything is invalid."""
    rows = rows_from_form(form)
    parsed = ParsedInvoiceForm(
        rows,
        None,
        issue_date=form.get("issue_date", ""),
        sale_date=form.get("sale_date", "") or form.get("issue_date", ""),
        term=form.get("term", "14"),
        contractor_id=form.get("contractor_id", ""),
    )
    errors = parsed.errors
    contractor_id = int(parsed.contractor_id) if parsed.contractor_id.isdigit() else None
    if contractor_id is None:
        errors.append("Wybierz kontrahenta")
    issue = _parse_date(parsed.issue_date, "Data wystawienia", errors)
    sale = _parse_date(parsed.sale_date, "Data sprzedaży", errors)
    term_text = parsed.term.strip()
    if not term_text.isdigit():
        errors.append("Termin płatności musi być liczbą dni")
    lines: list[LineInput] = []
    for index, row in enumerate(rows, start=1):
        quantity = parse_decimal_strict(row.quantity)
        price = parse_decimal_strict(row.price)
        if quantity is None:
            errors.append(f"Pozycja {index}: ilość musi być liczbą")
        if price is None:
            errors.append(f"Pozycja {index}: cena musi być liczbą")
        if quantity is not None and price is not None:
            valid, rate = _parse_income_rate(row.rate)
            if not valid:
                errors.append(f"Pozycja {index}: nieznana stawka ryczałtu")
                continue
            lines.append(
                LineInput(row.name.strip(), quantity, row.unit.strip(), price, row.vat, rate)
            )
    if errors or contractor_id is None or issue is None or sale is None or not term_text.isdigit():
        return parsed
    parsed.data = InvoiceInput(contractor_id, issue, sale, int(term_text), tuple(lines))
    return parsed
