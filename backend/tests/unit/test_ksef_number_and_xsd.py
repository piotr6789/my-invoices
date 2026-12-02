import socket
from datetime import date
from pathlib import Path

import pytest

from myinvoices.integrations.ksef.ksef_number import KsefNumber, crc8
from myinvoices.integrations.ksef.xsd import (
    MAX_INVOICE_BYTES,
    fa3_schema,
    technical_problems,
    validate_fa3,
)
from tests.unit.ksef_samples import ksef_number, sales_invoice_xml

OFFICIAL_EXAMPLE = "5265877635-20250826-0100001AF629-AF"  # official docs example, privacy-ignore


# ---- KSeF number -------------------------------------------------------------------------------


def test_the_official_documentation_example_is_valid() -> None:
    parsed = KsefNumber.parse(OFFICIAL_EXAMPLE)
    assert parsed.seller_nip == "5265877635"
    assert parsed.accepted_on == date(2025, 8, 26)
    assert str(parsed) == OFFICIAL_EXAMPLE
    assert KsefNumber.is_valid(OFFICIAL_EXAMPLE)


def test_crc8_matches_the_documented_checksum() -> None:
    assert f"{crc8(OFFICIAL_EXAMPLE[:32].encode()):02X}" == "AF"
    assert crc8(b"") == 0


def test_generated_numbers_validate() -> None:
    assert KsefNumber.parse(ksef_number(day="20261231")).accepted_on == date(2026, 12, 31)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "35 characters"),
        (OFFICIAL_EXAMPLE[:-1], "35 characters"),
        (OFFICIAL_EXAMPLE.lower(), "35 characters"),
        (OFFICIAL_EXAMPLE[:-2] + "00", "checksum"),
        (OFFICIAL_EXAMPLE.replace("-", "_"), "35 characters"),
    ],
)
def test_invalid_numbers_are_rejected(text: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        KsefNumber.parse(text)
    assert not KsefNumber.is_valid(text)


def test_a_number_with_an_impossible_date_is_rejected() -> None:
    with pytest.raises(ValueError, match="invalid date"):
        KsefNumber.parse(ksef_number(day="20261340"))


# ---- XSD validation ----------------------------------------------------------------------------


def test_a_well_formed_sales_invoice_is_valid() -> None:
    assert validate_fa3(sales_invoice_xml()) == []


def test_the_schema_loads_without_any_network_access(monkeypatch: pytest.MonkeyPatch) -> None:
    fa3_schema.cache_clear()

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    assert validate_fa3(sales_invoice_xml()) == []
    fa3_schema.cache_clear()


def test_missing_required_elements_are_reported_with_line_numbers() -> None:
    broken = sales_invoice_xml().replace(b"<P_2>1/12/2026</P_2>", b"")
    problems = validate_fa3(broken)
    assert problems
    assert any("P_2" in p or "P_6" in p for p in problems)
    assert all(p.startswith("line ") for p in problems)


def test_wrong_value_types_are_reported() -> None:
    problems = validate_fa3(sales_invoice_xml(gross="not-a-number"))
    assert any("P_15" in p for p in problems)


def test_an_unknown_namespace_is_rejected() -> None:
    other = sales_invoice_xml().replace(b"/2025/06/25/13775/", b"/2099/01/01/00000/")
    assert validate_fa3(other)


def test_malformed_xml_is_reported_not_raised() -> None:
    problems = validate_fa3(b"<Faktura><oops></Faktura>")
    assert any("not well-formed" in p for p in problems)


def test_a_non_invoice_document_is_rejected() -> None:
    assert validate_fa3(b"<root/>")


def test_entities_are_not_expanded_and_files_are_not_read(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-CONTENT", encoding="utf-8")
    attack = (
        f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY leak SYSTEM "{secret.as_uri()}">]>'
        "<x>&leak;</x>"
    ).encode()
    problems = validate_fa3(attack)
    assert problems
    assert "TOP-SECRET-CONTENT" not in " ".join(problems)


# ---- KSeF technical rules ----------------------------------------------------------------------


def test_clean_invoice_has_no_technical_problems() -> None:
    assert technical_problems(sales_invoice_xml()) == []


def test_byte_order_mark_is_rejected() -> None:
    assert any(
        "byte order mark" in p for p in technical_problems(b"\xef\xbb\xbf" + sales_invoice_xml())
    )


def test_other_encodings_in_the_declaration_are_rejected() -> None:
    xml = sales_invoice_xml().replace(b'encoding="UTF-8"', b'encoding="windows-1250"')
    assert any("encoding" in p for p in technical_problems(xml))
    accepted = sales_invoice_xml().replace(b'encoding="UTF-8"', b"encoding='utf-8'")
    assert technical_problems(accepted) == []


def test_processing_instructions_are_rejected_but_the_declaration_is_not() -> None:
    with_pi = sales_invoice_xml().replace(
        b"<Faktura", b'<?xml-stylesheet href="x.xsl"?><Faktura', 1
    )
    assert any("processing instruction" in p for p in technical_problems(with_pi))
    assert not any("processing" in p for p in technical_problems(sales_invoice_xml()))


@pytest.mark.parametrize("codepoint", [0x84, 0x7F, 0x9F, 0xFDD0, 0x1FFFE])
def test_discouraged_unicode_characters_are_rejected(codepoint: int) -> None:
    char = chr(codepoint)
    xml = sales_invoice_xml().replace("Rozwój".encode(), f"Roz{char}wój".encode())
    assert any("Unicode" in p for p in technical_problems(xml))


def test_invoices_over_one_megabyte_are_rejected() -> None:
    big = sales_invoice_xml() + b" " * MAX_INVOICE_BYTES
    assert any("exceeds" in p for p in technical_problems(big))


def test_invalid_utf8_is_reported() -> None:
    assert any("not valid UTF-8" in p for p in technical_problems(b"<a>\xff\xfe</a>"))


def test_a_received_number_with_a_nonstandard_checksum_is_accepted_but_typed_ones_are_not() -> None:
    odd = OFFICIAL_EXAMPLE[:-2] + ("00" if not OFFICIAL_EXAMPLE.endswith("00") else "01")
    assert not KsefNumber.is_valid(odd)
    assert KsefNumber.parse(odd, verify_checksum=False).seller_nip == OFFICIAL_EXAMPLE[:10]
