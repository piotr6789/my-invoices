"""Certificate (XAdES) login against a mocked KSeF; keys are generated per test run."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml.xades import XAdESSignatureConfiguration, XAdESVerifier

from myinvoices.integrations.ksef.factory import build_ksef_client
from myinvoices.integrations.ksef.http_client import HttpKsefClient, KsefSendingDisabledError
from myinvoices.integrations.ksef.xades import CertificateError, KsefCertificate

NIP = "0000000000"  # privacy-ignore: fictional
NOW = dt.datetime(2026, 12, 7, 12, tzinfo=dt.UTC)
PASSWORD = "correct horse"


def write_pair(folder: Path, name: str = "ksef") -> tuple[Path, Path]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test")])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    crt, pem = folder / f"{name}.crt", folder / f"{name}.key"
    crt.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    pem.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(PASSWORD.encode()),
        )
    )
    return crt, pem


def test_the_signed_request_verifies_and_carries_the_context(tmp_path: Path) -> None:
    crt, key = write_pair(tmp_path)
    signed = KsefCertificate.load(crt, key, PASSWORD).sign_auth_request("abc", NIP)
    XAdESVerifier().verify(
        signed,
        x509_cert=crt.read_text(),
        expect_config=XAdESSignatureConfiguration(expect_references=3),
    )
    root = etree.fromstring(signed)
    namespace = {"a": "http://ksef.mf.gov.pl/auth/token/2.0"}
    assert root.findtext("a:Challenge", namespaces=namespace) == "abc"
    assert root.findtext("a:ContextIdentifier/a:Nip", namespaces=namespace) == NIP


def test_unusable_certificates_are_explained_without_secrets(tmp_path: Path) -> None:
    crt, key = write_pair(tmp_path)
    other, _ = write_pair(tmp_path, "other")
    with pytest.raises(CertificateError, match="password") as wrong:
        KsefCertificate.load(crt, key, "nope")
    assert "nope" not in str(wrong.value)
    with pytest.raises(CertificateError, match="does not belong"):
        KsefCertificate.load(other, key, PASSWORD)
    with pytest.raises(CertificateError, match="cannot read"):
        KsefCertificate.load(tmp_path / "missing.crt", key, PASSWORD)
    assert PASSWORD not in repr(KsefCertificate.load(crt, key, PASSWORD))


def test_login_uses_the_certificate_and_never_enables_sending(tmp_path: Path) -> None:
    certificate = KsefCertificate.load(*write_pair(tmp_path), PASSWORD)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        path = request.url.path
        if path.endswith("/auth/challenge"):
            return httpx.Response(200, json={"challenge": "abc", "timestampMs": 1})
        if path.endswith("/auth/xades-signature"):
            assert request.headers["Content-Type"] == "application/xml"
            assert b"SignatureValue" in request.content
            return httpx.Response(
                202, json={"referenceNumber": "R", "authenticationToken": {"token": "a"}}
            )
        if "/auth/token/redeem" in path:
            pair = {"token": "t", "validUntil": "2026-12-07T13:00:00Z"}
            return httpx.Response(200, json={"accessToken": pair})
        if "/auth/" in path:
            return httpx.Response(200, json={"status": {"code": 200}})
        return httpx.Response(200, json={"invoices": [], "hasMore": False})

    client = HttpKsefClient(
        "prod",
        NIP,
        certificate=certificate,
        http=httpx.Client(
            base_url="https://example.invalid/v2", transport=httpx.MockTransport(handler)
        ),
        clock=lambda: NOW,
        sleep=lambda _: None,
    )
    client.fetch_purchase_invoices(NOW - dt.timedelta(days=1))
    assert any(p.endswith("/auth/xades-signature") for p in seen)
    assert not any(p.endswith("/auth/ksef-token") for p in seen)
    with pytest.raises(KsefSendingDisabledError):
        client.submit_invoice(b"<x/>")
    assert not any("/sessions" in p for p in seen)


def test_the_factory_accepts_a_certificate_without_a_token(tmp_path: Path) -> None:
    certificate = KsefCertificate.load(*write_pair(tmp_path), PASSWORD)
    client = build_ksef_client("prod", lambda: NOW, nip=NIP, certificate=certificate)
    assert isinstance(client, HttpKsefClient)
