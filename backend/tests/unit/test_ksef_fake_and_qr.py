import base64
import hashlib
from datetime import UTC, date, datetime, timedelta

import pytest

from myinvoices.integrations.ksef.client import (
    KsefError,
    KsefRateLimitedError,
    SubmissionState,
)
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.integrations.ksef.ksef_number import KsefNumber
from myinvoices.integrations.ksef.qr import invoice_hash_base64url, verification_url
from tests.unit.ksef_samples import SELLER_NIP, purchase_invoice_xml, sales_invoice_xml

NOW = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)


def client(pending_polls: int = 0) -> FakeKsefClient:
    return FakeKsefClient(lambda: NOW, pending_polls=pending_polls)


# ---- sending -----------------------------------------------------------------------------------


def test_a_valid_invoice_is_accepted_with_a_checksummed_dated_ksef_number() -> None:
    fake = client()
    reference = fake.submit_invoice(sales_invoice_xml())
    status = fake.get_submission_status(reference)
    assert status.state is SubmissionState.ACCEPTED
    assert status.ksef_number is not None
    parsed = KsefNumber.parse(status.ksef_number)  # the CRC-8 is valid
    assert parsed.seller_nip == SELLER_NIP
    assert parsed.accepted_on == date(2026, 12, 31)
    assert status.acquired_at == NOW
    assert status.upo is not None


def test_every_accepted_invoice_gets_a_distinct_number() -> None:
    fake = client()
    numbers = {
        fake.get_submission_status(
            fake.submit_invoice(sales_invoice_xml(number=f"{i}/12/2026"))
        ).ksef_number
        for i in range(1, 4)
    }
    assert len(numbers) == 3


def test_an_invalid_document_is_rejected_with_the_reason() -> None:
    fake = client()
    status = fake.get_submission_status(fake.submit_invoice(b"<Faktura/>"))
    assert status.state is SubmissionState.REJECTED
    assert status.reason
    assert status.ksef_number is None


def test_technical_rule_violations_are_rejected_like_in_ksef() -> None:
    fake = client()
    with_bom = b"\xef\xbb\xbf" + sales_invoice_xml()
    assert (
        fake.get_submission_status(fake.submit_invoice(with_bom)).state is SubmissionState.REJECTED
    )


def test_a_duplicate_is_rejected_by_seller_type_and_number() -> None:
    fake = client()
    fake.submit_invoice(sales_invoice_xml())
    duplicate = fake.get_submission_status(fake.submit_invoice(sales_invoice_xml()))
    assert duplicate.state is SubmissionState.REJECTED
    assert "440" in (duplicate.reason or "")
    other_number = fake.get_submission_status(
        fake.submit_invoice(sales_invoice_xml(number="2/12/2026"))
    )
    assert other_number.state is SubmissionState.ACCEPTED


def test_a_submission_can_stay_pending_for_a_number_of_polls() -> None:
    fake = client(pending_polls=2)
    reference = fake.submit_invoice(sales_invoice_xml())
    assert fake.get_submission_status(reference).state is SubmissionState.PENDING
    assert fake.get_submission_status(reference).state is SubmissionState.PENDING
    assert fake.get_submission_status(reference).state is SubmissionState.ACCEPTED


def test_unknown_references_and_downtime_raise_ksef_errors() -> None:
    fake = client()
    with pytest.raises(KsefError, match="unknown reference"):
        fake.get_submission_status("nope")
    fake.unavailable = True
    for call in (
        lambda: fake.submit_invoice(sales_invoice_xml()),
        lambda: fake.get_submission_status("x"),
        lambda: fake.fetch_purchase_invoices(None),
    ):
        with pytest.raises(KsefError, match="unavailable"):
            call()


def test_the_rate_limit_error_carries_the_wait_time() -> None:
    error = KsefRateLimitedError(30)
    assert error.retry_after == 30
    assert "30" in str(error)


# ---- receiving ---------------------------------------------------------------------------------


def test_delivered_invoices_are_fetched_in_receipt_order_after_a_point_in_time() -> None:
    fake = client()
    first = fake.deliver(purchase_invoice_xml(number="A"), NOW - timedelta(days=3))
    second = fake.deliver(purchase_invoice_xml(number="B"), NOW - timedelta(days=1))
    everything = fake.fetch_purchase_invoices(None)
    assert [i.ksef_number for i in everything.invoices] == [first, second]
    assert everything.high_water_mark == NOW
    later = fake.fetch_purchase_invoices(NOW - timedelta(days=2))
    assert [i.ksef_number for i in later.invoices] == [second]
    assert fake.fetch_purchase_invoices(NOW + timedelta(seconds=1)).invoices == []
    # the window starts at the mark inclusively; callers deduplicate by KSeF number
    assert [
        i.ksef_number for i in fake.fetch_purchase_invoices(NOW - timedelta(days=1)).invoices
    ] == [second]


def test_delivered_numbers_are_valid_ksef_numbers_for_the_supplier() -> None:
    fake = client()
    number = fake.deliver(purchase_invoice_xml(), NOW)
    assert KsefNumber.parse(number).accepted_on == date(2026, 12, 31)


# ---- QR link -----------------------------------------------------------------------------------


def test_the_hash_is_sha256_in_base64url_without_padding() -> None:
    xml = sales_invoice_xml()
    expected = base64.urlsafe_b64encode(hashlib.sha256(xml).digest()).decode().rstrip("=")
    assert invoice_hash_base64url(xml) == expected
    assert len(expected) == 43  # like the example in the official docs
    assert "=" not in expected


def test_verification_links_follow_the_documented_format() -> None:
    xml = sales_invoice_xml()
    url = verification_url("test", SELLER_NIP, date(2026, 2, 1), xml)
    assert (
        url
        == f"https://qr-test.ksef.mf.gov.pl/invoice/{SELLER_NIP}/01-02-2026/{invoice_hash_base64url(xml)}"
    )
    assert verification_url("prod", SELLER_NIP, date(2026, 12, 31), xml).startswith(
        "https://qr.ksef.mf.gov.pl/invoice/"
    )
    assert verification_url("demo", SELLER_NIP, date(2026, 12, 31), xml).startswith(
        "https://qr-demo.ksef.mf.gov.pl/invoice/"
    )


def test_there_is_no_verification_link_for_the_fake() -> None:
    with pytest.raises(ValueError, match="no QR host"):
        verification_url("fake", SELLER_NIP, date(2026, 12, 31), b"<x/>")


def test_a_late_invoice_appears_on_a_later_fetch_with_its_original_receipt_date() -> None:
    fake = client()
    receipt = datetime(2026, 11, 29, 9, tzinfo=UTC)
    number = fake.deliver_after_fetches(purchase_invoice_xml(number="LATE"), receipt, 2)
    assert fake.fetch_purchase_invoices(None).invoices == []
    second = fake.fetch_purchase_invoices(None).invoices
    assert [i.ksef_number for i in second] == [number]
    assert second[0].acquired_at == receipt  # accounting date stays in November
    assert second[0].storage_time == NOW  # but it was stored later, so incremental fetches see it
    assert fake.fetch_purchase_invoices(NOW).invoices == second  # visible from the mark onward
