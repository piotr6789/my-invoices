import contextlib
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from lxml import etree

from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.cost_invoice import CostInvoice, VatGroup
from myinvoices.domain.invoice import Invoice, InvoiceLine, VatMethod
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.vat import VAT_0, VAT_8, VAT_23, VAT_EXEMPT, VatRate
from myinvoices.integrations.ksef.fa3_builder import Fa3BuildError, build_fa3_xml
from myinvoices.integrations.ksef.fa3_parser import Fa3ParseError, parse_fa3, to_cost_invoice
from myinvoices.integrations.ksef.xsd import technical_problems, validate_fa3
from tests.unit.domain_factories import pln, seller
from tests.unit.ksef_samples import (
    BUYER_NIP,
    SELLER_NIP,
    ksef_number,
    purchase_invoice_xml,
    sales_invoice_xml,
)

NOW = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)
NS = "{http://crd.gov.pl/wzor/2025/06/25/13775/}"


def buyer() -> Contractor:
    return Contractor("Acme Sp. z o.o.", Nip(BUYER_NIP), "ul. Testowa 2, 00-001 Miasto")


def issued(*lines: InvoiceLine, vat_method: VatMethod = VatMethod.SUM_OF_LINES) -> Invoice:
    draft = Invoice(
        buyer(), date(2026, 12, 31), date(2026, 12, 31), 14, tuple(lines),
        seller=seller(), vat_method=vat_method,
    )  # fmt: skip
    return draft.issue(InvoiceNumber(1, Period(2026, 12)))


def hours(
    qty: str = "100", price: str = "150", rate: VatRate = VAT_23, unit: str = ""
) -> InvoiceLine:
    return InvoiceLine("Rozwój oprogramowania", Decimal(qty), unit, pln(price), rate)


def flatten(xml: bytes) -> dict[str, str]:
    """Element path -> text, numbers normalized, volatile header fields dropped."""
    result: dict[str, str] = {}

    def walk(node: etree._Element, path: str) -> None:
        tag = etree.QName(node).localname
        here = f"{path}/{tag}"
        children = list(node)
        if children:
            for child in children:
                walk(child, here)
            return
        text = (node.text or "").strip()
        with contextlib.suppress(ArithmeticError):
            text = format(Decimal(text).normalize(), "f")
        if tag not in ("DataWytworzeniaFa", "SystemInfo"):
            result[here] = text

    walk(etree.fromstring(xml), "")
    return result


# ---- builder -----------------------------------------------------------------------------------


def test_built_invoice_is_valid_utf8_without_bom_and_passes_the_schema() -> None:
    xml = build_fa3_xml(issued(hours()), created_at=NOW)
    assert validate_fa3(xml) == []
    assert technical_problems(xml) == []
    assert not xml.startswith(b"\xef\xbb\xbf")
    assert b"<?xml" in xml[:60]


def test_the_builder_matches_the_independent_infakt_shaped_template() -> None:
    built = flatten(build_fa3_xml(issued(hours()), created_at=NOW))
    template = flatten(sales_invoice_xml(seller_nip=SELLER_NIP, buyer_nip=BUYER_NIP))
    assert built == template


def test_rate_groups_follow_the_schema_fields() -> None:
    xml = build_fa3_xml(
        issued(hours(), hours("2", "50", VAT_8), hours("1", "10", VAT_0)), created_at=NOW
    )
    assert validate_fa3(xml) == []
    flat = flatten(xml)
    assert flat["/Faktura/Fa/P_13_1"] == "15000"
    assert flat["/Faktura/Fa/P_14_1"] == "3450"
    assert flat["/Faktura/Fa/P_13_2"] == "100"
    assert flat["/Faktura/Fa/P_14_2"] == "8"
    assert flat["/Faktura/Fa/P_13_6_1"] == "10"
    assert "/Faktura/Fa/P_14_6_1" not in flat
    assert flat["/Faktura/Fa/P_15"] == "18568"
    values = [e.text for e in etree.fromstring(xml).iter(f"{NS}P_12")]
    assert values == ["23", "8", "0 KR"]


def test_vat_is_the_sum_of_line_vats_exactly_like_infakt() -> None:
    lines = (hours("1", "10.10"), hours("1", "10.10"))
    flat = flatten(build_fa3_xml(issued(*lines), created_at=NOW))
    assert flat["/Faktura/Fa/P_13_1"] == "20.2"
    assert flat["/Faktura/Fa/P_14_1"] == "4.64"
    assert flat["/Faktura/Fa/P_15"] == "24.84"
    per_rate = flatten(
        build_fa3_xml(issued(*lines, vat_method=VatMethod.PER_RATE_SUM), created_at=NOW)
    )
    assert per_rate["/Faktura/Fa/P_14_1"] == "4.65"


def test_numbers_use_plain_minimal_decimals() -> None:
    xml = build_fa3_xml(issued(hours("7.50", "120", unit="godz.")), created_at=NOW).decode()
    assert "<P_8B>7.5</P_8B>" in xml or ">7.5</" in xml
    assert ">120</" in xml  # never 1.2E+2
    assert ">900.00</" in xml
    assert "E+" not in xml


def test_a_line_without_a_unit_has_no_unit_element_and_a_unit_is_kept() -> None:
    without = build_fa3_xml(issued(hours()), created_at=NOW)
    assert b"P_8A" not in without
    assert b"<P_8A>godz.</P_8A>" in build_fa3_xml(issued(hours(unit="godz.")), created_at=NOW)


def test_the_bank_account_is_normalized_and_optional_fields_are_omitted() -> None:
    xml = build_fa3_xml(issued(hours()), created_at=NOW).decode()
    assert f"<NrRB>{'0' * 26}</NrRB>" in xml
    assert "SWIFT" not in xml
    assert "<NazwaBanku>Bank Demo S.A.</NazwaBanku>" in xml


def test_special_characters_are_escaped_and_whitespace_collapsed() -> None:
    line = InvoiceLine("A & B <test>   dwa  spacje", Decimal(1), "", pln("10"), VAT_23)
    xml = build_fa3_xml(issued(line), created_at=NOW)
    assert validate_fa3(xml) == []
    assert b"A &amp; B &lt;test&gt; dwa spacje" in xml


def test_created_at_is_written_in_utc() -> None:
    from datetime import timedelta, timezone

    warsaw = datetime(2026, 12, 31, 18, 0, tzinfo=timezone(timedelta(hours=1)))
    assert b"2026-12-31T17:00:00Z" in build_fa3_xml(issued(hours()), created_at=warsaw)


@pytest.mark.parametrize(
    ("rate", "message"),
    [(VAT_EXEMPT, "not supported"), (VatRate("7%", Decimal(7)), "not supported")],
)
def test_unsupported_rates_are_refused_explicitly(rate: VatRate, message: str) -> None:
    with pytest.raises(Fa3BuildError, match=message):
        build_fa3_xml(issued(hours(rate=rate)), created_at=NOW)


def test_drafts_missing_sellers_and_naive_timestamps_are_refused() -> None:
    draft = Invoice(
        buyer(), date(2026, 12, 31), date(2026, 12, 31), 14, (hours(),), seller=seller()
    )
    with pytest.raises(Fa3BuildError, match="issued"):
        build_fa3_xml(draft, created_at=NOW)
    no_seller = Invoice(buyer(), date(2026, 12, 31), date(2026, 12, 31), 14, (hours(),)).issue(
        InvoiceNumber(1, Period(2026, 12))
    )
    with pytest.raises(Fa3BuildError, match="seller"):
        build_fa3_xml(no_seller, created_at=NOW)
    with pytest.raises(Fa3BuildError, match="timezone"):
        build_fa3_xml(issued(hours()), created_at=datetime(2026, 12, 31, 17, 0))  # noqa: DTZ001


def test_built_invoices_round_trip_through_the_parser() -> None:
    invoice = issued(hours(), hours("2", "50", VAT_8))
    parsed = parse_fa3(build_fa3_xml(invoice, created_at=NOW))
    totals = invoice.totals
    assert parsed.net == totals.net
    assert parsed.vat == totals.vat
    assert parsed.gross == totals.gross
    assert parsed.number == "1/12/2026"
    assert parsed.seller_nip == SELLER_NIP
    assert parsed.warnings == ()


# ---- parser ------------------------------------------------------------------------------------

REALISTIC_VARIANTS = {
    "basic": lambda: purchase_invoice_xml(),
    "tns prefix": lambda: purchase_invoice_xml(prefix="tns:"),
    "period instead of sale date": lambda: purchase_invoice_xml(
        sale=None, period=("2026-11-01", "2026-11-30")
    ),
    "exempt": lambda: purchase_invoice_xml(
        groups=(("P_13_7", None, "50.00", None),), gross="50.00", exempt_note=True
    ),
    "two rates": lambda: purchase_invoice_xml(
        groups=(("P_13_1", "P_14_1", "100.00", "23.00"), ("P_13_2", "P_14_2", "50.00", "4.00")),
        gross="177.00",
    ),
    "extra charges": lambda: purchase_invoice_xml(
        settlement=(
            "<Rozliczenie><Obciazenia><Kwota>0.19</Kwota><Powod>Opłaty nieobjęte VAT</Powod>"
            "</Obciazenia><SumaObciazen>0.19</SumaObciazen><DoZaplaty>123.19</DoZaplaty></Rozliczenie>"
        )
    ),
    "already paid": lambda: purchase_invoice_xml(
        payment=(
            "<Platnosc><Zaplacono>1</Zaplacono><DataZaplaty>2026-12-05</DataZaplaty>"
            "<FormaPlatnosci>2</FormaPlatnosci></Platnosc>"
        )
    ),
    "prepayment": lambda: purchase_invoice_xml(
        payment=(
            "<Platnosc><TerminPlatnosci><Termin>2026-12-05</Termin></TerminPlatnosci>"
            "<PlatnoscInna>1</PlatnoscInna><OpisPlatnosci>Przedpłata</OpisPlatnosci></Platnosc>"
        )
    ),
}


@pytest.mark.parametrize("name", REALISTIC_VARIANTS)
def test_the_sample_documents_are_valid_fa3_so_the_tests_are_realistic(name: str) -> None:
    assert validate_fa3(REALISTIC_VARIANTS[name]()) == []


def test_basic_purchase_invoice_is_parsed() -> None:
    parsed = parse_fa3(purchase_invoice_xml())
    assert parsed.seller_name == "Dostawca Demo S.A."
    assert parsed.number == "FV/2026/0001"
    assert parsed.issue_date == date(2026, 12, 5)
    assert parsed.sale_date == date(2026, 12, 5)
    assert parsed.net == pln("100.00")
    assert parsed.vat == pln("23.00")
    assert parsed.gross == pln("123.00")
    assert parsed.groups == (VatGroup("23%", pln("100.00"), pln("23.00")),)
    assert parsed.invoice_type == "VAT"
    assert parsed.warnings == ()


def test_namespace_prefix_does_not_matter() -> None:
    assert parse_fa3(purchase_invoice_xml(prefix="tns:")) == parse_fa3(purchase_invoice_xml())


def test_a_period_replaces_the_sale_date() -> None:
    parsed = parse_fa3(REALISTIC_VARIANTS["period instead of sale date"]())
    assert parsed.sale_date is None
    assert parsed.period_end == date(2026, 11, 30)


def test_exempt_groups_have_no_vat() -> None:
    parsed = parse_fa3(REALISTIC_VARIANTS["exempt"]())
    assert parsed.groups == (VatGroup("zw", pln("50.00"), pln("0")),)
    assert parsed.vat.is_zero()
    assert parsed.gross == pln("50.00")


def test_several_rate_groups_are_summed() -> None:
    parsed = parse_fa3(REALISTIC_VARIANTS["two rates"]())
    assert [g.label for g in parsed.groups] == ["23%", "8%"]
    assert parsed.net == pln("150.00")
    assert parsed.vat == pln("27.00")
    assert parsed.warnings == ()


def test_totals_come_from_the_groups_not_from_extra_charges_or_payment_blocks() -> None:
    for name in ("extra charges", "already paid", "prepayment"):
        parsed = parse_fa3(REALISTIC_VARIANTS[name]())
        assert parsed.gross == pln("123.00"), name
        assert parsed.vat == pln("23.00"), name


def test_gross_only_lines_do_not_matter_because_totals_are_read() -> None:
    lines = (
        "<FaWiersz><NrWierszaFa>1</NrWierszaFa><P_7>Paliwo demo</P_7><P_8A>L</P_8A>"
        "<P_8B>20.5</P_8B><P_9B>5.27</P_9B><P_11A>108.00</P_11A><P_12>8</P_12></FaWiersz>"
    )
    xml = purchase_invoice_xml(
        groups=(("P_13_2", "P_14_2", "100.00", "8.00"),), gross="108.00", lines=lines
    )
    assert validate_fa3(xml) == []
    parsed = parse_fa3(xml)
    assert parsed.net == pln("100.00")
    assert parsed.vat == pln("8.00")


def test_a_mismatching_gross_is_reported_as_a_warning() -> None:
    parsed = parse_fa3(purchase_invoice_xml(gross="124.00"))
    assert any("P_15" in w for w in parsed.warnings)


def test_corrections_are_parsed_with_negative_amounts_and_a_warning() -> None:
    xml = purchase_invoice_xml(
        kind="KOR",
        groups=(("P_13_1", "P_14_1", "-20.00", "-4.60"),),
        gross="-24.60",
    )
    parsed = parse_fa3(xml)
    assert parsed.invoice_type == "KOR"
    assert parsed.vat == pln("-4.60")
    assert any("KOR" in w for w in parsed.warnings)


@pytest.mark.parametrize(
    ("xml", "message"),
    [
        (b"<broken", "not well-formed"),
        (b"<root/>", "not an FA"),
        (
            sales_invoice_xml().replace(b"/2025/06/25/13775/", b"/2099/01/01/00000/"),
            "not an FA",
        ),
        (purchase_invoice_xml(currency="EUR"), "unsupported currency"),
        (purchase_invoice_xml(number=""), "no number"),
        (purchase_invoice_xml(groups=()), "no VAT rate groups"),
        (purchase_invoice_xml(gross="abc"), "not a number"),
        (purchase_invoice_xml(issue_date="05.12.2026"), "not a date"),
    ],
)
def test_unreadable_documents_raise_a_clear_error(xml: bytes, message: str) -> None:
    with pytest.raises(Fa3ParseError, match=message):
        parse_fa3(xml)


def test_an_fa2_invoice_with_the_older_namespace_and_prefix_is_parsed() -> None:
    xml = purchase_invoice_xml().replace(b"/2025/06/25/13775/", b"/2023/06/29/12648/")
    parsed = parse_fa3(xml)
    assert parsed.groups
    assert parsed.gross == parsed.net + parsed.vat


def test_a_document_without_a_fa_section_is_rejected() -> None:
    xml = f'<Faktura xmlns="{NS[1:-1]}"><Naglowek/></Faktura>'.encode()
    with pytest.raises(Fa3ParseError, match="no Fa section"):
        parse_fa3(xml)


def test_the_parser_does_not_expand_entities(tmp_path: object) -> None:
    attack = (
        b'<?xml version="1.0"?><!DOCTYPE f [<!ENTITY x "INJECTED">]>'
        b'<Faktura xmlns="http://crd.gov.pl/wzor/2025/06/25/13775/"><Fa><KodWaluty>PLN</KodWaluty>'
        b"<P_2>&x;</P_2></Fa></Faktura>"
    )
    try:
        parsed = parse_fa3(attack)
    except Fa3ParseError:
        return  # refusing the document is fine too
    assert "INJECTED" not in parsed.number


# ---- cost invoice from a received document -----------------------------------------------------


def test_the_cost_invoice_takes_its_accounting_month_from_the_ksef_number() -> None:
    parsed = parse_fa3(purchase_invoice_xml(issue_date="2026-11-30", sale=None))
    cost = to_cost_invoice(parsed, ksef_number(day="20261202"))
    assert cost.issue_date == date(2026, 11, 30)
    assert cost.acquired_on == date(2026, 12, 2)
    assert cost.period == Period(2026, 12)  # received in December, issued in November
    assert cost.net == pln("100.00")
    assert cost.vat == pln("23.00")
    assert cost.seller_nip == parsed.seller_nip
    assert cost.groups == parsed.groups


def test_an_invalid_ksef_number_is_refused() -> None:
    with pytest.raises(ValueError, match="35 characters"):
        to_cost_invoice(parse_fa3(purchase_invoice_xml()), "nonsense")


def test_cost_invoices_without_a_receipt_date_fall_back_to_the_issue_date() -> None:
    cost = CostInvoice("K", "s", "n", date(2026, 11, 30), pln("1"), pln("0.23"))
    assert cost.period == Period(2026, 11)
    assert cost.acquired_on is None
    assert Money.zero(Currency.PLN).is_zero()
