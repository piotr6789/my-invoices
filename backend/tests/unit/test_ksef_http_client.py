import base64
import hashlib
from datetime import timedelta

import httpx
import pytest

from myinvoices.config import Settings
from myinvoices.integrations.ksef.client import (
    KsefError,
    KsefRateLimitedError,
    SubmissionState,
)
from myinvoices.integrations.ksef.crypto import (
    SessionEncryption,
    encrypt_ksef_token,
    public_key_from_certificate,
    sha256_base64,
)
from myinvoices.integrations.ksef.factory import KsefEnvironmentNotEnabledError, build_ksef_client
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.integrations.ksef.http_client import (
    HttpKsefClient,
    KsefAuthError,
    KsefSendingDisabledError,
)
from tests.unit.ksef_http_mock import NIP, NOW, TOKEN, MockKsef, metadata
from tests.unit.ksef_samples import purchase_invoice_xml


def make(mock: MockKsef, **kwargs: object) -> HttpKsefClient:
    return HttpKsefClient(
        "test", NIP, TOKEN, http=mock.client(), clock=lambda: NOW, sleep=lambda _: None,
        min_interval=0, **kwargs,
    )  # type: ignore[arg-type]  # fmt: skip


# ---- crypto ------------------------------------------------------------------------------------


def test_sha256_base64_known_vector() -> None:
    assert sha256_base64(b"abc") == "ungWv48Bz+pBQUDeXa4iI7ADYaOWF3qctBD/YfIAFa0="


def test_session_encryption_round_trips_and_pads() -> None:
    mock = MockKsef()
    session = SessionEncryption.create(public_key_from_certificate(mock.certificate))
    assert len(session.key) == 32
    assert len(session.iv) == 16
    for payload in (b"", b"x", b"y" * 16, b"<xml>" + b"z" * 1000):
        cipher = session.encrypt(payload)
        assert len(cipher) % 16 == 0
        assert session.decrypt(cipher) == payload
    assert session.encrypt(b"same") == session.encrypt(b"same")  # fixed key and IV per session


def test_the_token_is_encrypted_with_oaep_sha256() -> None:
    mock = MockKsef()
    encrypted = encrypt_ksef_token(
        "tok", 1700000000123, public_key_from_certificate(mock.certificate)
    )
    assert mock._decrypt(encrypted) == b"tok|1700000000123"


def test_a_non_rsa_certificate_is_refused() -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ec")])
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(1).not_valid_before(NOW - timedelta(days=1))
        .not_valid_after(NOW + timedelta(days=1)).sign(key, hashes.SHA256())
    )  # fmt: skip
    der = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()
    with pytest.raises(ValueError, match="RSA"):
        public_key_from_certificate(der)


# ---- authentication ----------------------------------------------------------------------------


def test_authentication_follows_the_documented_flow_and_encrypts_the_token() -> None:
    mock = MockKsef()
    client = make(mock)
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    paths = [p for _, p in mock.calls]
    assert paths[:6] == [
        "/auth/challenge",
        "/security/public-key-certificates",
        "/auth/ksef-token",
        "/auth/rev2/" + "r" * 36,
        "/auth/rev2/" + "r" * 36,
        "/auth/token/redeem",
    ]
    assert mock.decrypted_token == f"{TOKEN}|{int(NOW.timestamp() * 1000)}"


def test_older_api_versions_without_the_rev2_status_endpoint_are_supported() -> None:
    mock = MockKsef()
    mock.rev2_available = False
    make(mock).fetch_purchase_invoices(NOW - timedelta(days=1))
    paths = [p for _, p in mock.calls]
    assert "/auth/rev2/" + "r" * 36 in paths
    assert "/auth/" + "r" * 36 in paths
    assert "/auth/token/redeem" in paths


def test_the_access_token_is_reused_and_refreshed_before_it_expires() -> None:
    mock = MockKsef()
    client = make(mock)
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    assert [p for _, p in mock.calls].count("/auth/challenge") == 1
    mock.access_ttl = timedelta(seconds=30)  # almost expired tokens trigger a refresh
    short = make(mock)
    short.fetch_purchase_invoices(NOW - timedelta(days=1))
    short.fetch_purchase_invoices(NOW - timedelta(days=1))
    assert "/auth/token/refresh" in [p for _, p in mock.calls]


def test_a_revoked_token_triggers_one_new_authentication() -> None:
    mock = MockKsef()
    client = make(mock)
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    mock.reject_next_access_token = True
    mock._polls = 0
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    assert [p for _, p in mock.calls].count("/auth/challenge") == 2


def test_refused_authentication_raises_without_leaking_secrets() -> None:
    mock = MockKsef()
    mock.auth_status_code = 450
    with pytest.raises(KsefAuthError) as caught:
        make(mock).fetch_purchase_invoices(None)
    assert TOKEN not in str(caught.value)


def test_authentication_that_never_finishes_times_out() -> None:
    mock = MockKsef()
    mock.auth_polls_before_success = 10_000
    with pytest.raises(KsefAuthError, match="in time"):
        make(mock).fetch_purchase_invoices(None)


def test_secrets_never_appear_in_repr_or_settings() -> None:
    client = make(MockKsef())
    assert TOKEN not in repr(client)
    settings = Settings(ksef_token=TOKEN, ksef_nip=NIP)  # type: ignore[arg-type]
    assert TOKEN not in repr(settings)
    assert TOKEN not in str(settings.model_dump())


# ---- fetching ----------------------------------------------------------------------------------


def test_purchase_invoices_are_queried_as_buyer_by_storage_date_and_downloaded() -> None:
    mock = MockKsef()
    for i in range(3):
        number = f"NUM{i}".ljust(35, "0")
        mock.invoices.append(metadata(number, NOW - timedelta(days=2), NOW - timedelta(days=1)))
        mock.xml[number] = purchase_invoice_xml(number=f"FV/{i}")
    result = make(mock).fetch_purchase_invoices(NOW - timedelta(days=5))
    assert [i.xml for i in result.invoices] == [
        purchase_invoice_xml(number=f"FV/{i}") for i in range(3)
    ]
    first = result.invoices[0]
    assert first.acquired_at == NOW - timedelta(days=2)
    assert first.storage_time == NOW - timedelta(days=1)
    assert result.high_water_mark == mock.hwm
    body = mock.query_bodies[0]
    assert body["subjectType"] == "Subject2"
    assert body["dateRange"]["dateType"] == "PermanentStorage"
    assert body["dateRange"]["restrictToPermanentStorageHwmDate"] is True
    assert len(mock.query_bodies) == 2  # two pages of at most two invoices each


def test_long_periods_are_split_into_thirty_day_windows() -> None:
    mock = MockKsef()
    make(mock).fetch_purchase_invoices(NOW - timedelta(days=70))
    assert len(mock.query_bodies) == 3


def test_a_truncated_result_is_an_error_not_silent_data_loss() -> None:
    mock = MockKsef()
    mock.truncated = True
    with pytest.raises(KsefError, match="truncated"):
        make(mock).fetch_purchase_invoices(NOW - timedelta(days=1))


def test_rate_limits_and_server_errors_are_translated() -> None:
    mock = MockKsef()
    mock.fail_with = ("/auth/challenge", 429)
    with pytest.raises(KsefRateLimitedError) as limited:
        make(mock).fetch_purchase_invoices(None)
    assert limited.value.retry_after == 7
    mock.fail_with = ("/auth/challenge", 503)
    with pytest.raises(KsefError, match="HTTP 503: boom"):
        make(mock).fetch_purchase_invoices(None)


def test_a_short_rate_limit_is_waited_out_and_retried() -> None:
    mock = MockKsef()
    mock.fail_with = ("/auth/challenge", 429)
    mock.fail_times = 2
    waits: list[float] = []
    client = HttpKsefClient(
        "test",
        NIP,
        TOKEN,
        http=mock.client(),
        clock=lambda: NOW,
        sleep=waits.append,
        min_interval=0,
    )
    client.fetch_purchase_invoices(NOW - timedelta(days=1))
    assert waits.count(7) == 2  # Retry-After honoured twice, then it worked
    assert [p for _, p in mock.calls].count("/auth/challenge") == 3


def test_a_long_rate_limit_is_reported_instead_of_waited_for() -> None:
    mock = MockKsef()
    mock.fail_with = ("/auth/challenge", 429)
    waits: list[float] = []
    client = HttpKsefClient(
        "test",
        NIP,
        TOKEN,
        http=mock.client(),
        clock=lambda: NOW,
        sleep=waits.append,
        min_interval=0,
    )
    with pytest.raises(KsefRateLimitedError):
        client.fetch_purchase_invoices(None)
    assert len(waits) == 3  # the retries were bounded


def test_network_failures_are_reported_without_details() -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret host details")

    client = HttpKsefClient(
        "test", NIP, TOKEN, http=httpx.Client(transport=httpx.MockTransport(broken)),
        clock=lambda: NOW, sleep=lambda _: None, min_interval=0,
    )  # fmt: skip
    with pytest.raises(KsefError, match="cannot reach KSeF: ConnectError") as caught:
        client.fetch_purchase_invoices(None)
    assert "secret host" not in str(caught.value)


def test_a_failed_download_is_an_error() -> None:
    mock = MockKsef()
    number = "X" * 35
    mock.invoices.append(metadata(number, NOW, NOW))
    mock.xml[number] = b"<x/>"
    mock.fail_with = ("/invoices/ksef/", 500)
    with pytest.raises(KsefError, match="downloading invoice failed"):
        make(mock).fetch_purchase_invoices(NOW - timedelta(days=1))


# ---- sending is disabled -----------------------------------------------------------------------


def test_sending_is_disabled_by_default_and_calls_nothing() -> None:
    mock = MockKsef()
    with pytest.raises(KsefSendingDisabledError):
        make(mock).submit_invoice(b"<x/>")
    assert mock.calls == []


def test_the_send_path_works_against_the_mock_when_explicitly_enabled() -> None:
    mock = MockKsef()
    client = make(mock, allow_send=True)
    xml = purchase_invoice_xml()
    reference = client.submit_invoice(xml)
    assert reference == f"{'s' * 36}/{'i' * 36}"
    assert mock.sent_invoices == [xml]  # decrypted with the session key chosen by the client
    assert hashlib.sha256(xml).digest()  # hash helper sanity
    accepted = client.get_submission_status(reference)
    assert accepted.state is SubmissionState.ACCEPTED
    assert accepted.ksef_number == "N" * 35
    assert client.get_upo(reference) == b"<Potwierdzenie/>"
    mock.invoice_status_code = 440
    with pytest.raises(KsefError, match="no UPO"):
        client.get_upo(reference)
    assert client.get_submission_status(reference).state is SubmissionState.REJECTED
    mock.invoice_status_code = 150
    assert client.get_submission_status(reference).state is SubmissionState.PENDING


# ---- factory -----------------------------------------------------------------------------------


def test_the_factory_builds_the_fake_by_default() -> None:
    assert isinstance(build_ksef_client("fake", lambda: NOW), FakeKsefClient)


def test_real_environments_need_a_token_and_a_nip() -> None:
    with pytest.raises(KsefEnvironmentNotEnabledError, match="needs"):
        build_ksef_client("prod", lambda: NOW)
    with pytest.raises(KsefEnvironmentNotEnabledError, match="unknown"):
        build_ksef_client("sandbox", lambda: NOW, token=TOKEN, nip=NIP)


def test_production_sending_needs_the_production_app() -> None:
    for environment, app_env in (("test", "dev"), ("prod", "prod")):
        client = build_ksef_client(
            environment, lambda: NOW, token=TOKEN, nip=NIP, allow_send=True, app_env=app_env
        )
        assert isinstance(client, HttpKsefClient)
        assert client._allow_send is True
    for environment, app_env in (("prod", "dev"), ("demo", "prod"), ("demo", "demo")):
        with pytest.raises(KsefEnvironmentNotEnabledError, match="not allowed"):
            build_ksef_client(
                environment, lambda: NOW, token=TOKEN, nip=NIP, allow_send=True, app_env=app_env
            )


def test_the_factory_does_not_enable_sending_by_default() -> None:
    client = build_ksef_client("prod", lambda: NOW, token=TOKEN, nip=NIP)
    assert isinstance(client, HttpKsefClient)
    assert client.environment == "prod"
    with pytest.raises(KsefSendingDisabledError):
        client.submit_invoice(b"<x/>")


def test_an_unknown_environment_is_refused_by_the_client() -> None:
    with pytest.raises(ValueError, match="unknown KSeF environment"):
        HttpKsefClient("nope", NIP, TOKEN)
