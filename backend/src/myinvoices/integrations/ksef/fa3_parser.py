"""Parse a received FA(3) invoice into what the app needs from a purchase invoice.

Real invoices differ a lot (see docs/04-ksef.md): the namespace may be the default or ``tns:``
prefixed (so elements are matched by namespace URI, never by prefix), VAT exists per rate group
(``P_13_x``/``P_14_x``), lines may carry only gross values, the sale date may be a period and
extra charges may follow in ``Rozliczenie``. Totals come from the rate groups, never from lines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from lxml import etree

from myinvoices.domain.cost_invoice import CostInvoice, VatGroup
from myinvoices.domain.money import Currency, Money
from myinvoices.integrations.ksef.ksef_number import KsefNumber
from myinvoices.integrations.ksef.xsd import secure_parser

NS = "{http://crd.gov.pl/wzor/2025/06/25/13775/}"

# (net field, VAT field, label shown to the user); VAT field None means the group has no VAT amount.
_GROUPS: tuple[tuple[str, str | None, str], ...] = (
    ("P_13_1", "P_14_1", "23%"),
    ("P_13_2", "P_14_2", "8%"),
    ("P_13_3", "P_14_3", "5%"),
    ("P_13_4", "P_14_4", "ryczałt"),
    ("P_13_5", "P_14_5", "OSS"),
    ("P_13_6_1", None, "0%"),
    ("P_13_6_2", None, "0% WDT"),
    ("P_13_6_3", None, "0% eksport"),
    ("P_13_7", None, "zw"),
    ("P_13_8", None, "np"),
    ("P_13_9", None, "np UE"),
    ("P_13_10", None, "oo"),
    ("P_13_11", None, "marża"),
)


class Fa3ParseError(ValueError):
    """The document is not a purchase invoice this app can read."""


@dataclass(frozen=True, slots=True)
class ParsedInvoice:
    seller_nip: str
    seller_name: str
    number: str
    issue_date: date
    sale_date: date | None
    period_end: date | None
    currency: str
    invoice_type: str
    groups: tuple[VatGroup, ...]
    gross: Money
    warnings: tuple[str, ...] = field(default=())

    @property
    def net(self) -> Money:
        return Money.sum((g.net for g in self.groups), Currency.PLN)

    @property
    def vat(self) -> Money:
        return Money.sum((g.vat for g in self.groups), Currency.PLN)


def _find(node: etree._Element, path: str) -> etree._Element | None:
    return node.find("/".join(f"{NS}{part}" for part in path.split("/")))


def _text(node: etree._Element, path: str) -> str | None:
    element = _find(node, path)
    return None if element is None or element.text is None else element.text.strip()


def _decimal(text: str | None, field_name: str) -> Decimal:
    try:
        return Decimal(text or "")
    except InvalidOperation as error:
        raise Fa3ParseError(f"{field_name} is not a number: {text!r}") from error


def _date(text: str | None, field_name: str) -> date:
    try:
        return date.fromisoformat(text or "")
    except ValueError as error:
        raise Fa3ParseError(f"{field_name} is not a date: {text!r}") from error


def _pln(value: Decimal) -> Money:
    return Money(value, Currency.PLN)


def parse_fa3(xml: bytes) -> ParsedInvoice:
    try:
        root = etree.fromstring(xml, parser=secure_parser())
    except etree.XMLSyntaxError as error:
        raise Fa3ParseError(f"not well-formed XML: {error}") from error
    if root.tag != f"{NS}Faktura":
        raise Fa3ParseError("not an FA(3) invoice (unexpected root element or namespace)")

    fa = _find(root, "Fa")
    if fa is None:
        raise Fa3ParseError("the invoice has no Fa section")

    currency = _text(fa, "KodWaluty") or ""
    if currency != "PLN":
        raise Fa3ParseError(f"unsupported currency {currency!r}: only PLN invoices are handled")

    number = _text(fa, "P_2")
    if not number:
        raise Fa3ParseError("the invoice has no number (P_2)")
    seller_name = _text(root, "Podmiot1/DaneIdentyfikacyjne/Nazwa") or ""
    seller_nip = _text(root, "Podmiot1/DaneIdentyfikacyjne/NIP") or ""

    sale_text = _text(fa, "P_6")
    period_end_text = _text(fa, "OkresFa/P_6_Do")
    warnings: list[str] = []

    groups: list[VatGroup] = []
    for net_field, vat_field, label in _GROUPS:
        net_text = _text(fa, net_field)
        if net_text is None:
            continue
        vat_text = _text(fa, vat_field) if vat_field else None
        vat = _decimal(vat_text, vat_field) if vat_field and vat_text else Decimal(0)
        groups.append(VatGroup(label, _pln(_decimal(net_text, net_field)), _pln(vat)))
    if not groups:
        raise Fa3ParseError("the invoice has no VAT rate groups (P_13_x)")

    gross = _pln(_decimal(_text(fa, "P_15"), "P_15"))
    parsed_net = Money.sum((g.net for g in groups), Currency.PLN)
    parsed_vat = Money.sum((g.vat for g in groups), Currency.PLN)
    if parsed_net + parsed_vat != gross:
        warnings.append("gross (P_15) differs from the sum of the rate groups")
    invoice_type = _text(fa, "RodzajFaktury") or "VAT"
    if invoice_type != "VAT":
        warnings.append(f"invoice type {invoice_type}: amounts may be corrections")

    return ParsedInvoice(
        seller_nip=seller_nip,
        seller_name=seller_name,
        number=number,
        issue_date=_date(_text(fa, "P_1"), "P_1"),
        sale_date=_date(sale_text, "P_6") if sale_text else None,
        period_end=_date(period_end_text, "OkresFa/P_6_Do") if period_end_text else None,
        currency=currency,
        invoice_type=invoice_type,
        groups=tuple(groups),
        gross=gross,
        warnings=tuple(warnings),
    )


def to_cost_invoice(parsed: ParsedInvoice, ksef_number: str) -> CostInvoice:
    """Combine a parsed invoice with its KSeF number (validated; its date is the receipt date)."""
    number = KsefNumber.parse(ksef_number)
    return CostInvoice(
        ksef_number=number.value,
        seller_name=parsed.seller_name,
        number=parsed.number,
        issue_date=parsed.issue_date,
        net=parsed.net,
        vat=parsed.vat,
        acquired_on=number.accepted_on,
        seller_nip=parsed.seller_nip,
        invoice_type=parsed.invoice_type,
        groups=parsed.groups,
    )
