#!/usr/bin/env python3
"""One-off setup for the KSeF TEST environment: self-signed certificate, XAdES login and a token.

TEST ONLY and synthetic data only. The host is fixed to ``api-test.ksef.mf.gov.pl`` and the script
refuses anything else. It never touches PRODUCTION and never uses the owner's NIP or token.

What it does (documented in docs/04-ksef.md):
  1. makes a self-signed RSA certificate for a random fictional NIP (personal certificate:
     givenName, surname, serialNumber=TINPL-<NIP>, commonName, countryName=PL),
  2. logs in with an XAdES-signed AuthTokenRequest (POST /auth/xades-signature),
  3. creates a KSeF token with InvoiceRead and InvoiceWrite (POST /tokens),
  4. stores key, certificate, NIP and token under ``data/ksef-test/`` (git-ignored).
The token is never printed.

Run from the backend folder:   uv run --with signxml python ../scripts/ksef_test_setup.py
"""

from __future__ import annotations

import datetime as dt
import json
import random
import sys
import time
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml.xades import XAdESSigner

BASE = "https://api-test.ksef.mf.gov.pl/v2"
OUT = Path(__file__).resolve().parents[1] / "data" / "ksef-test"
NS = "http://ksef.mf.gov.pl/auth/token/2.0"
WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)


def fictional_nip() -> str:
    """A random 10-digit NIP with a valid checksum (never a real taxpayer's, by construction of
    being random; collisions on the shared TEST environment are harmless)."""
    while True:
        digits = [random.randint(1, 9)] + [random.randint(0, 9) for _ in range(8)]  # noqa: S311
        control = sum(w * d for w, d in zip(WEIGHTS, digits, strict=True)) % 11
        if control != 10:
            return "".join(map(str, digits)) + str(control)


def make_certificate(nip: str) -> tuple[bytes, bytes]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.GIVEN_NAME, "Test"),
            x509.NameAttribute(NameOID.SURNAME, "Testowy"),
            x509.NameAttribute(NameOID.SERIAL_NUMBER, f"TINPL-{nip}"),
            x509.NameAttribute(NameOID.COMMON_NAME, "Test Testowy"),
            x509.NameAttribute(NameOID.COUNTRY_NAME, "PL"),
        ]
    )
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return (
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        cert.public_bytes(serialization.Encoding.PEM),
    )


def sign_request(challenge: str, nip: str, key_pem: bytes, cert_pem: bytes) -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="utf-8"?>'
        f'<AuthTokenRequest xmlns="{NS}"><Challenge>{challenge}</Challenge>'
        f"<ContextIdentifier><Nip>{nip}</Nip></ContextIdentifier>"
        f"<SubjectIdentifierType>certificateSubject</SubjectIdentifierType></AuthTokenRequest>"
    )
    root = etree.fromstring(xml.encode("utf-8"))
    signer = XAdESSigner(
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
        c14n_algorithm="http://www.w3.org/TR/2001/REC-xml-c14n-20010315",
    )
    signed = signer.sign(root, key=key_pem, cert=cert_pem)
    return etree.tostring(signed, xml_declaration=True, encoding="utf-8")


def check(response: httpx.Response, what: str) -> dict:
    if response.status_code >= 400:
        print(f"{what} failed: HTTP {response.status_code}\n{response.text[:1500]}", file=sys.stderr)
        raise SystemExit(1)
    return response.json() if response.content else {}


def main() -> int:
    assert BASE.startswith("https://api-test.ksef.mf.gov.pl/"), "TEST host only"
    OUT.mkdir(parents=True, exist_ok=True)
    nip = fictional_nip()
    key_pem, cert_pem = make_certificate(nip)
    (OUT / "key.pem").write_bytes(key_pem)
    (OUT / "cert.pem").write_bytes(cert_pem)
    (OUT / "nip.txt").write_text(nip)
    print(f"fictional NIP for TEST: {nip}")

    with httpx.Client(base_url=BASE, timeout=30) as http:
        challenge = check(http.post("/auth/challenge"), "challenge")["challenge"]
        signed = sign_request(challenge, nip, key_pem, cert_pem)
        started = check(
            http.post(
                "/auth/xades-signature",
                content=signed,
                headers={"Content-Type": "application/xml"},
                params={"verifyCertificateChain": "false"},
            ),
            "XAdES login",
        )
        auth = started["authenticationToken"]["token"]
        reference = started["referenceNumber"]
        bearer = {"Authorization": f"Bearer {auth}"}
        for _ in range(30):
            status = check(http.get(f"/auth/{reference}", headers=bearer), "login status")["status"]
            if status["code"] == 200:
                break
            if status["code"] != 100:
                print(f"login refused: {status}", file=sys.stderr)
                return 1
            time.sleep(1)
        else:
            print("login did not finish in time", file=sys.stderr)
            return 1
        tokens = check(http.post("/auth/token/redeem", headers=bearer), "token redeem")
        access = {"Authorization": f"Bearer {tokens['accessToken']['token']}"}
        created = check(
            http.post(
                "/tokens",
                headers=access,
                json={
                    "permissions": ["InvoiceRead", "InvoiceWrite"],
                    "description": "MyInvoices TEST token",
                },
            ),
            "token creation",
        )
        print("token request accepted, keys:", sorted(created))
        value = created.get("token")
        ref = created.get("referenceNumber")
        for _ in range(30):
            if ref:
                detail = check(http.get(f"/tokens/{ref}", headers=access), "token status")
                if detail.get("status") == "Active":
                    value = value or detail.get("token")
                    break
                if detail.get("status") == "Failed":
                    print("token generation failed", file=sys.stderr)
                    return 1
            time.sleep(1)
        if not value:
            print("the response carried no token value; see keys above", file=sys.stderr)
            return 1
        (OUT / "token.txt").write_text(value)
        (OUT / "info.json").write_text(json.dumps({"nip": nip, "reference": ref}))
    print(f"done: certificate, NIP and token stored in {OUT} (token not printed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
