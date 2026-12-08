"""Build an FA(3) invoice document from a domain :class:`Invoice`.

The structure follows the invoices inFakt sends (see docs/04-ksef.md): VAT only per rate in
``P_13_x``/``P_14_x``, no per-line VAT amount, the unit optional, constant annotations. Supported
VAT rates: 23%, 8%, 5% and 0% (domestic). Exempt (``zw``) lines need a legal basis and are refused
explicitly rather than guessed. The output is UTF-8 without BOM and has no processing
instructions; callers validate it with ``xsd.validate_fa3`` before sending.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal

from lxml import etree

from myinvoices.domain.invoice import Invoice
from myinvoices.domain.money import Money
from myinvoices.domain.period import Period
from myinvoices.domain.vat import VatRate

NS = "http://crd.gov.pl/wzor/2025/06/25/13775/"
SYSTEM_INFO = "MyInvoices"

# VAT rate (percent) -> (net field, VAT field or None, value of P_12)
_RATE_FIELDS: dict[Decimal, tuple[str, str | None, str]] = {
    Decimal(23): ("P_13_1", "P_14_1", "23"),
    Decimal(8): ("P_13_2", "P_14_2", "8"),
    Decimal(5): ("P_13_3", "P_14_3", "5"),
    Decimal(0): ("P_13_6_1", None, "0 KR"),
}


class Fa3BuildError(ValueError):
    """The invoice cannot be expressed as FA(3) with what is supported today."""


def _text(parent: etree._Element, tag: str, value: str) -> etree._Element:
    element = etree.SubElement(parent, f"{{{NS}}}{tag}")
    element.text = value
    return element


def _amount(value: Money) -> str:
    return format(value.amount.quantize(Decimal("0.01")), "f")


def _number(value: Decimal) -> str:
    """A minimal plain decimal: ``120`` stays ``120``, ``7.50`` becomes ``7.5`` (no exponent)."""
    return format(value.normalize(), "f")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _rate_fields(rate: VatRate) -> tuple[str, str | None, str]:
    fields = _RATE_FIELDS.get(rate.percent)
    if rate.label == "zw" or fields is None:
        raise Fa3BuildError(f"the VAT rate {rate.label!r} is not supported yet")
    return fields


def _account(value: str) -> str:
    return re.sub(r"[\s-]", "", value).upper()


def build_fa3_xml(invoice: Invoice, *, created_at: datetime) -> bytes:
    """Serialize an issued invoice to FA(3) XML bytes (UTF-8, no BOM)."""
    if not invoice.is_issued or invoice.number is None:
        raise Fa3BuildError("only an issued invoice can be sent")
    seller = invoice.seller
    if seller is None:
        raise Fa3BuildError("the invoice has no seller data")
    if created_at.tzinfo is None:
        raise Fa3BuildError("created_at must be timezone-aware")

    root = etree.Element(f"{{{NS}}}Faktura", nsmap={None: NS})

    header = etree.SubElement(root, f"{{{NS}}}Naglowek")
    code = _text(header, "KodFormularza", "FA")
    code.set("kodSystemowy", "FA (3)")
    code.set("wersjaSchemy", "1-0E")
    _text(header, "WariantFormularza", "3")
    _text(header, "DataWytworzeniaFa", created_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
    _text(header, "SystemInfo", SYSTEM_INFO)

    party1 = etree.SubElement(root, f"{{{NS}}}Podmiot1")
    ident1 = etree.SubElement(party1, f"{{{NS}}}DaneIdentyfikacyjne")
    _text(ident1, "NIP", seller.nip.digits)
    _text(ident1, "Nazwa", _clean(seller.name))
    address1 = etree.SubElement(party1, f"{{{NS}}}Adres")
    _text(address1, "KodKraju", "PL")
    _text(address1, "AdresL1", _clean(seller.address))

    buyer = invoice.contractor
    party2 = etree.SubElement(root, f"{{{NS}}}Podmiot2")
    ident2 = etree.SubElement(party2, f"{{{NS}}}DaneIdentyfikacyjne")
    _text(ident2, "NIP", buyer.nip.digits)
    _text(ident2, "Nazwa", _clean(buyer.name))
    address2 = etree.SubElement(party2, f"{{{NS}}}Adres")
    _text(address2, "KodKraju", "PL")
    _text(address2, "AdresL1", _clean(buyer.address))
    _text(party2, "JST", "2")
    _text(party2, "GV", "2")

    fa = etree.SubElement(root, f"{{{NS}}}Fa")
    _text(fa, "KodWaluty", "PLN")
    _text(fa, "P_1", invoice.issue_date.isoformat())
    _text(fa, "P_2", str(invoice.number))
    _text(fa, "P_6", invoice.sale_date.isoformat())

    totals = invoice.totals
    groups = sorted(totals.by_rate, key=lambda g: _rate_fields(g.vat_rate)[0])
    for group in groups:
        net_field, vat_field, _ = _rate_fields(group.vat_rate)
        _text(fa, net_field, _amount(group.net))
        if vat_field is not None:
            _text(fa, vat_field, _amount(group.vat))
    _text(fa, "P_15", _amount(totals.gross))

    annotations = etree.SubElement(fa, f"{{{NS}}}Adnotacje")
    for tag in ("P_16", "P_17", "P_18", "P_18A"):
        _text(annotations, tag, "2")
    _text(etree.SubElement(annotations, f"{{{NS}}}Zwolnienie"), "P_19N", "1")
    _text(etree.SubElement(annotations, f"{{{NS}}}NoweSrodkiTransportu"), "P_22N", "1")
    _text(annotations, "P_23", "2")
    _text(etree.SubElement(annotations, f"{{{NS}}}PMarzy"), "P_PMarzyN", "1")
    correction = invoice.correction
    _text(fa, "RodzajFaktury", "KOR" if correction else "VAT")
    if correction:
        _text(fa, "PrzyczynaKorekty", _clean(correction.reason))
        # 1: counts at the original invoice's date, 2: at the correction's date
        issued_in = Period.of(invoice.issue_date)
        _text(fa, "TypKorekty", "2" if correction.accounting == issued_in else "1")
        original = etree.SubElement(fa, f"{{{NS}}}DaneFaKorygowanej")
        _text(original, "DataWystFaKorygowanej", correction.original_issue_date.isoformat())
        _text(original, "NrFaKorygowanej", correction.original_number)
        if correction.original_ksef_number:
            _text(original, "NrKSeF", "1")
            _text(original, "NrKSeFFaKorygowanej", correction.original_ksef_number)
        else:
            _text(original, "NrKSeFN", "1")

    before = correction.before if correction else ()
    rows = [(i, ln, True) for i, ln in enumerate(before, start=1)]
    rows += [(i, ln, False) for i, ln in enumerate(invoice.lines, start=1)]
    for index, line, is_before in rows:
        _, _, rate_value = _rate_fields(line.vat_rate)
        row = etree.SubElement(fa, f"{{{NS}}}FaWiersz")
        _text(row, "NrWierszaFa", str(index))
        _text(row, "P_7", _clean(line.name))
        if line.unit.strip():
            _text(row, "P_8A", _clean(line.unit))
        _text(row, "P_8B", _number(line.quantity))
        _text(row, "P_9A", _number(line.unit_net.amount))
        _text(row, "P_11", _amount(line.net))
        _text(row, "P_12", rate_value)
        if is_before:
            _text(row, "StanPrzed", "1")

    payment = etree.SubElement(fa, f"{{{NS}}}Platnosc")
    _text(
        etree.SubElement(payment, f"{{{NS}}}TerminPlatnosci"),
        "Termin",
        invoice.due_date.isoformat(),
    )
    _text(payment, "FormaPlatnosci", "6")
    bank = etree.SubElement(payment, f"{{{NS}}}RachunekBankowy")
    _text(bank, "NrRB", _account(seller.bank_account))
    if seller.swift.strip():
        _text(bank, "SWIFT", _clean(seller.swift))
    if seller.bank_name.strip():
        _text(bank, "NazwaBanku", _clean(seller.bank_name))

    document: bytes = etree.tostring(root, xml_declaration=True, encoding="UTF-8")
    return document
