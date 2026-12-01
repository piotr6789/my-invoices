"""The KSeF verification link ("KOD I") encoded in the QR code of an online invoice.

Format (official docs, ``kody-qr.md``): ``{qrHost}/invoice/{sellerNip}/{DD-MM-YYYY of P_1}/{SHA-256
of the XML file, Base64URL without padding}``.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import date

QR_HOSTS = {
    "test": "https://qr-test.ksef.mf.gov.pl",
    "demo": "https://qr-demo.ksef.mf.gov.pl",
    "prod": "https://qr.ksef.mf.gov.pl",
}


def invoice_hash_base64url(xml: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(xml).digest()).decode().rstrip("=")


def verification_url(environment: str, seller_nip: str, issue_date: date, xml: bytes) -> str:
    """The link for an invoice accepted by a real environment (never for the fake)."""
    host = QR_HOSTS.get(environment)
    if host is None:
        raise ValueError(f"no QR host for environment {environment!r}")
    return f"{host}/invoice/{seller_nip}/{issue_date:%d-%m-%Y}/{invoice_hash_base64url(xml)}"
