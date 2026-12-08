"""Building JPK_V7M(3), JPK_EWP(4) and JPK_FA(4) documents.

Amounts keep grosze in the registers; the VAT declaration inside JPK_V7M is in whole zloty, each
field rounded on its own (half up), as the accountant's files do.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal

from lxml import etree

from myinvoices.integrations.jpk.model import (
    FullInvoice,
    LedgerRow,
    PurchaseDocument,
    SalesDocument,
    Taxpayer,
)

SYSTEM_NAME = "MyInvoices"

V7M_NS = "http://crd.gov.pl/wzor/2025/12/19/14090/"
V7M_ETD = "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/09/13/eD/DefinicjeTypy/"
EWP_NS = "http://jpk.mf.gov.pl/wzor/2024/10/30/10301/"
EWP_ETD = "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/"
FA_NS = "http://jpk.mf.gov.pl/wzor/2022/02/17/02171/"
FA_ETD = "http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2018/08/24/eD/DefinicjeTypy/"

# VAT rate -> (register and declaration field of the net amount, of the tax or None)
_V7M_SALES: dict[Decimal, tuple[int, int | None]] = {
    Decimal(0): (13, None),
    Decimal(5): (15, 16),
    Decimal(8): (17, 18),
    Decimal(23): (19, 20),
}
_FA_GROUPS: dict[Decimal, tuple[str, str]] = {
    Decimal(23): ("P_13_1", "P_14_1"),
    Decimal(8): ("P_13_2", "P_14_2"),
    Decimal(5): ("P_13_3", "P_14_3"),
}


class JpkError(ValueError):
    """The data cannot be expressed in the file with what is supported today."""


class _Writer:
    def __init__(self, namespace: str, types: str) -> None:
        self.ns = namespace
        self.types = types
        self.root = etree.Element(f"{{{namespace}}}JPK", nsmap={"tns": namespace, "etd": types})

    def node(self, parent: etree._Element, tag: str, **attributes: str) -> etree._Element:
        return etree.SubElement(parent, f"{{{self.ns}}}{tag}", attributes)

    def text(self, parent: etree._Element, tag: str, value: object, **attributes: str) -> None:
        self.node(parent, tag, **attributes).text = str(value)

    def typed(self, parent: etree._Element, tag: str, value: object) -> None:
        etree.SubElement(parent, f"{{{self.types}}}{tag}").text = str(value)

    def person(self, parent: etree._Element, taxpayer: Taxpayer) -> None:
        person = self.node(parent, "OsobaFizyczna")
        self.typed(person, "NIP", taxpayer.nip)
        self.typed(person, "ImiePierwsze", taxpayer.first_name)
        self.typed(person, "Nazwisko", taxpayer.last_name)
        self.typed(person, "DataUrodzenia", taxpayer.birth_date.isoformat())
        self.text(person, "Email", taxpayer.email)

    def serialize(self) -> bytes:
        document: bytes = etree.tostring(self.root, xml_declaration=True, encoding="UTF-8")
        return document


def _money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), ROUND_HALF_UP), "f")


def _whole(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), ROUND_HALF_UP))


def _total(values: Sequence[Decimal]) -> Decimal:
    return sum(values, Decimal(0))


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True, slots=True)
class VatSummary:
    """The declaration figures of a month, in whole zloty."""

    fields: dict[int, int]

    @property
    def output_tax(self) -> int:
        return self.fields.get(38, 0)

    @property
    def input_tax(self) -> int:
        return self.fields.get(48, 0)

    @property
    def to_pay(self) -> int:
        return self.fields.get(51, 0)

    @property
    def surplus(self) -> int:
        return self.fields.get(53, 0)


def summarize(
    sales: Sequence[SalesDocument],
    purchases: Sequence[PurchaseDocument],
    carried: int = 0,
) -> VatSummary:
    """``carried`` is the previous declaration's surplus to be carried forward (its P_62)."""
    totals: dict[int, Decimal] = {}
    for document in sales:
        for rate in document.rates:
            if rate.label == "zw" or rate.percent not in _V7M_SALES:
                raise JpkError(f"the VAT rate {rate.label!r} is not supported in JPK_V7M")
            net_field, tax_field = _V7M_SALES[rate.percent]
            totals[net_field] = totals.get(net_field, Decimal(0)) + rate.net
            if tax_field is not None:
                totals[tax_field] = totals.get(tax_field, Decimal(0)) + rate.vat
    fields = {number: _whole(value) for number, value in totals.items()}
    fields[37] = sum(fields.get(net, 0) for net, _ in _V7M_SALES.values())
    fields[38] = sum(fields.get(tax, 0) for _, tax in _V7M_SALES.values() if tax is not None)
    if purchases:
        fields[42] = _whole(_total([p.net for p in purchases]))
        fields[43] = _whole(_total([p.vat for p in purchases]))
    if carried:
        fields[39] = carried
    fields[48] = carried + fields.get(43, 0)
    balance = fields[38] - fields[48]
    fields[51] = max(balance, 0)
    if balance < 0:
        fields[53] = fields[62] = -balance  # carried to the next month
    return VatSummary(fields)


def build_v7m(
    taxpayer: Taxpayer,
    year: int,
    month: int,
    sales: Sequence[SalesDocument],
    purchases: Sequence[PurchaseDocument],
    *,
    created_at: datetime,
    correction: bool = False,
    carried: int = 0,
) -> bytes:
    summary = summarize(sales, purchases, carried)
    w = _Writer(V7M_NS, V7M_ETD)

    header = w.node(w.root, "Naglowek")
    w.text(header, "KodFormularza", "JPK_VAT", kodSystemowy="JPK_V7M (3)", wersjaSchemy="1-0E")
    w.text(header, "WariantFormularza", 3)
    w.text(header, "DataWytworzeniaJPK", _stamp(created_at))
    w.text(header, "NazwaSystemu", SYSTEM_NAME)
    w.text(header, "CelZlozenia", 2 if correction else 1, poz="P_7")
    w.text(header, "KodUrzedu", taxpayer.tax_office)
    w.text(header, "Rok", year)
    w.text(header, "Miesiac", month)

    w.person(w.node(w.root, "Podmiot1", rola="Podatnik"), taxpayer)

    declaration = w.node(w.root, "Deklaracja")
    form = w.node(declaration, "Naglowek")
    w.text(
        form,
        "KodFormularzaDekl",
        "VAT-7",
        kodSystemowy="VAT-7 (23)",
        kodPodatku="VAT",
        rodzajZobowiazania="Z",
        wersjaSchemy="1-0E",
    )
    w.text(form, "WariantFormularzaDekl", 23)
    positions = w.node(declaration, "PozycjeSzczegolowe")
    for number in sorted(summary.fields):
        w.text(positions, f"P_{number}", summary.fields[number])
    w.text(declaration, "Pouczenia", 1)

    records = w.node(w.root, "Ewidencja")
    output_tax = Decimal(0)
    for index, document in enumerate(sales, start=1):
        row = w.node(records, "SprzedazWiersz")
        w.text(row, "LpSprzedazy", index)
        w.text(row, "NrKontrahenta", document.buyer_nip)
        w.text(row, "NazwaKontrahenta", document.buyer_name)
        w.text(row, "DowodSprzedazy", document.number)
        w.text(row, "DataWystawienia", document.issue_date.isoformat())
        if document.sale_date != document.issue_date:
            w.text(row, "DataSprzedazy", document.sale_date.isoformat())
        w.text(row, "NrKSeF", document.ksef_number)
        for rate in sorted(document.rates, key=lambda r: r.percent):
            net_field, tax_field = _V7M_SALES[rate.percent]
            w.text(row, f"K_{net_field}", _money(rate.net))
            if tax_field is not None:
                w.text(row, f"K_{tax_field}", _money(rate.vat))
                output_tax += rate.vat
    control = w.node(records, "SprzedazCtrl")
    w.text(control, "LiczbaWierszySprzedazy", len(sales))
    w.text(control, "PodatekNalezny", _money(output_tax))
    for index, purchase in enumerate(purchases, start=1):
        row = w.node(records, "ZakupWiersz")
        w.text(row, "LpZakupu", index)
        w.text(row, "NrDostawcy", purchase.seller_nip or "BRAK")
        w.text(row, "NazwaDostawcy", purchase.seller_name)
        w.text(row, "DowodZakupu", purchase.number)
        w.text(row, "DataZakupu", purchase.issue_date.isoformat())
        if purchase.received and purchase.received != purchase.issue_date:
            w.text(row, "DataWplywu", purchase.received.isoformat())
        w.text(row, "NrKSeF", purchase.ksef_number)
        w.text(row, "K_42", _money(purchase.net))
        w.text(row, "K_43", _money(purchase.vat))
    control = w.node(records, "ZakupCtrl")
    w.text(control, "LiczbaWierszyZakupow", len(purchases))
    w.text(control, "PodatekNaliczony", _money(_total([p.vat for p in purchases])))
    return w.serialize()


def build_ewp(
    taxpayer: Taxpayer,
    year: int,
    rows: Sequence[LedgerRow],
    *,
    created_at: datetime,
) -> bytes:
    w = _Writer(EWP_NS, EWP_ETD)
    header = w.node(w.root, "Naglowek")
    w.text(header, "KodFormularza", "JPK_EWP", kodSystemowy="JPK_EWP (4)", wersjaSchemy="1-0")
    w.text(header, "WariantFormularza", 4)
    w.text(header, "CelZlozenia", 1)
    w.text(header, "DataWytworzeniaJPK", _stamp(created_at))
    w.text(header, "DataOd", date(year, 1, 1).isoformat())
    w.text(header, "DataDo", date(year, 12, 31).isoformat())
    w.text(header, "KodUrzedu", taxpayer.tax_office)

    w.person(w.node(w.root, "Podmiot1", rola="Podatnik"), taxpayer)

    for index, entry in enumerate(rows, start=1):
        row = w.node(w.root, "EWPWiersz")
        w.text(row, "K_1", index)
        w.text(row, "K_2", entry.entry_date.isoformat())
        w.text(row, "K_3", entry.revenue_date.isoformat())
        w.text(row, "K_4", entry.number)
        if entry.ksef_number:
            w.text(row, "K_5", entry.ksef_number)
        w.text(row, "K_6", "PL")
        w.text(row, "K_7", entry.buyer_nip)
        w.text(row, "K_8", _money(entry.amount))
        w.text(row, "K_9", format(entry.rate.normalize(), "f"))
    control = w.node(w.root, "EWPCtrl")
    w.text(control, "LiczbaWierszy", len(rows))
    w.text(control, "SumaPrzychodow", _money(_total([r.amount for r in rows])))
    return w.serialize()


def build_fa(
    taxpayer: Taxpayer,
    start: date,
    end: date,
    invoices: Sequence[FullInvoice],
    *,
    created_at: datetime,
) -> bytes:
    if not invoices:
        raise JpkError("there are no invoices in the chosen period")
    w = _Writer(FA_NS, FA_ETD)
    header = w.node(w.root, "Naglowek")
    w.text(header, "KodFormularza", "JPK_FA", kodSystemowy="JPK_FA (4)", wersjaSchemy="1-0")
    w.text(header, "WariantFormularza", 4)
    w.text(header, "CelZlozenia", 1)
    w.text(header, "DataWytworzeniaJPK", _stamp(created_at))
    w.text(header, "DataOd", start.isoformat())
    w.text(header, "DataDo", end.isoformat())
    w.text(header, "KodUrzedu", taxpayer.tax_office)

    company = w.node(w.root, "Podmiot1")
    identity = w.node(company, "IdentyfikatorPodmiotu")
    w.text(identity, "NIP", taxpayer.nip)
    w.text(identity, "PelnaNazwa", taxpayer.full_name)
    address = w.node(company, "AdresPodmiotu")
    for tag, value in (
        ("KodKraju", "PL"),
        ("Wojewodztwo", taxpayer.voivodeship),
        ("Powiat", taxpayer.county),
        ("Gmina", taxpayer.commune),
        ("Ulica", taxpayer.street),
        ("NrDomu", taxpayer.house),
        ("NrLokalu", taxpayer.flat),
        ("Miejscowosc", taxpayer.city),
        ("KodPocztowy", taxpayer.postal_code),
    ):
        if value:
            w.typed(address, tag, value)

    total = Decimal(0)
    for invoice in invoices:
        document = invoice.document
        node = w.node(w.root, "Faktura")
        w.text(node, "KodWaluty", "PLN")
        w.text(node, "P_1", document.issue_date.isoformat())
        w.text(node, "P_2A", document.number)
        w.text(node, "P_3A", document.buyer_name)
        w.text(node, "P_3B", invoice.buyer_address)
        w.text(node, "P_3C", invoice.seller_name)
        w.text(node, "P_3D", invoice.seller_address)
        w.text(node, "P_4B", taxpayer.nip)
        w.text(node, "P_5B", document.buyer_nip)
        if document.sale_date != document.issue_date:
            w.text(node, "P_6", document.sale_date.isoformat())
        gross = Decimal(0)
        for rate in sorted(document.rates, key=lambda r: -r.percent):
            if rate.label == "zw" or rate.percent not in _FA_GROUPS:
                raise JpkError(f"the VAT rate {rate.label!r} is not supported in JPK_FA")
            net_tag, tax_tag = _FA_GROUPS[rate.percent]
            w.text(node, net_tag, _money(rate.net))
            w.text(node, tax_tag, _money(rate.vat))
            gross += rate.net + rate.vat
        total += gross
        w.text(node, "P_15", _money(gross))
        for tag in ("P_16", "P_17", "P_18", "P_18A", "P_19", "P_20", "P_21", "P_22", "P_23"):
            w.text(node, tag, "false")
        w.text(node, "P_106E_2", "false")
        w.text(node, "P_106E_3", "false")
        w.text(node, "RodzajFaktury", "KOREKTA" if invoice.corrects else "VAT")
        if invoice.corrects:
            w.text(node, "PrzyczynaKorekty", invoice.correction_reason or "")
            w.text(node, "NrFaKorygowanej", invoice.corrects)
    control = w.node(w.root, "FakturaCtrl")
    w.text(control, "LiczbaFaktur", len(invoices))
    w.text(control, "WartoscFaktur", _money(total))

    rows = [(invoice.document.number, line) for invoice in invoices for line in invoice.rows]
    for number, line in rows:
        row = w.node(w.root, "FakturaWiersz")
        w.text(row, "P_2B", number)
        w.text(row, "P_7", line.name)
        if line.unit:
            w.text(row, "P_8A", line.unit)
        w.text(row, "P_8B", format(line.quantity.normalize(), "f"))
        w.text(row, "P_9A", _money(line.unit_net))
        w.text(row, "P_11", _money(line.net))
        w.text(row, "P_12", line.rate_label.rstrip("%"))
    control = w.node(w.root, "FakturaWierszCtrl")
    w.text(control, "LiczbaWierszyFaktur", len(rows))
    w.text(control, "WartoscWierszyFaktur", _money(_total([line.net for _, line in rows])))
    return w.serialize()
