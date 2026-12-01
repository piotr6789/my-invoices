"""Cryptography required by the KSeF 2.0 API (official docs: uwierzytelnianie, sesja-interaktywna).

* KSeF token authentication: ``"<token>|<timestampMs>"`` encrypted with RSA-OAEP (SHA-256, MGF1)
  using the Ministry's public key, Base64.
* Invoice sending: a fresh AES-256 key and 128-bit IV per session, the key encrypted with the
  same kind of RSA-OAEP, invoices encrypted with AES-256-CBC (PKCS#7), SHA-256 hashes in Base64.
"""

from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass

from cryptography import x509
from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


def public_key_from_certificate(certificate_b64: str) -> rsa.RSAPublicKey:
    """The RSA public key of a Base64 DER certificate (as returned by the KSeF API)."""
    certificate = x509.load_der_x509_certificate(base64.b64decode(certificate_b64))
    key = certificate.public_key()
    if not isinstance(key, rsa.RSAPublicKey):
        raise ValueError("the KSeF certificate does not contain an RSA public key")
    return key


def _oaep() -> asym_padding.OAEP:
    return asym_padding.OAEP(
        mgf=asym_padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None
    )


def encrypt_ksef_token(token: str, timestamp_ms: int, public_key: rsa.RSAPublicKey) -> str:
    """Base64 RSA-OAEP ciphertext of ``token|timestampMs`` for ``POST /auth/ksef-token``."""
    payload = f"{token}|{timestamp_ms}".encode()
    return base64.b64encode(public_key.encrypt(payload, _oaep())).decode()


def sha256_base64(data: bytes) -> str:
    return base64.b64encode(hashlib.sha256(data).digest()).decode()


@dataclass(frozen=True, slots=True)
class SessionEncryption:
    """Per-session symmetric key material and what the API needs to know about it."""

    key: bytes
    iv: bytes
    encrypted_key_b64: str
    iv_b64: str

    @classmethod
    def create(cls, public_key: rsa.RSAPublicKey) -> SessionEncryption:
        key, iv = os.urandom(32), os.urandom(16)
        return cls(
            key,
            iv,
            base64.b64encode(public_key.encrypt(key, _oaep())).decode(),
            base64.b64encode(iv).decode(),
        )

    def encrypt(self, plaintext: bytes) -> bytes:
        padder = padding.PKCS7(128).padder()
        padded = padder.update(plaintext) + padder.finalize()
        encryptor = Cipher(algorithms.AES(self.key), modes.CBC(self.iv)).encryptor()
        return encryptor.update(padded) + encryptor.finalize()

    def decrypt(self, ciphertext: bytes) -> bytes:
        decryptor = Cipher(algorithms.AES(self.key), modes.CBC(self.iv)).decryptor()
        padded = decryptor.update(ciphertext) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(padded) + unpadder.finalize()


def generate_test_rsa_key() -> rsa.RSAPrivateKey:
    """A throwaway key pair, for tests only."""
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def public_key_pem(key: rsa.RSAPublicKey) -> bytes:
    return key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
