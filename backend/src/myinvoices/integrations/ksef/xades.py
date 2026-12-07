"""Signing the KSeF authentication request with a KSeF certificate (enveloped XAdES).

Used instead of a KSeF token. The private key stays in an encrypted file next to the database;
nothing here logs it or puts it into an error message.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from lxml import etree
from signxml.xades import XAdESSigner  # type: ignore[attr-defined]  # not in __all__

AUTH_NAMESPACE = "http://ksef.mf.gov.pl/auth/token/2.0"
# signxml digests the signed properties with inclusive C14N, so the signature has to use it too
# (exclusive C14N makes KSeF answer 9105, see docs/04-ksef.md).
C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"


class CertificateError(RuntimeError):
    """The certificate or key cannot be used. The message never contains secret material."""


@dataclass(frozen=True, slots=True, repr=False)
class KsefCertificate:
    certificate_pem: bytes
    key: ec.EllipticCurvePrivateKey | rsa.RSAPrivateKey

    def __repr__(self) -> str:
        return "KsefCertificate(...)"

    @classmethod
    def load(cls, certificate: Path, key: Path, password: str | None) -> KsefCertificate:
        try:
            certificate_pem = certificate.read_bytes()
            key_pem = key.read_bytes()
        except OSError as error:
            raise CertificateError(f"cannot read the KSeF certificate or key: {error}") from None
        try:
            loaded = serialization.load_pem_private_key(
                key_pem, password.encode() if password else None
            )
        except (ValueError, TypeError):
            raise CertificateError("the key password is missing or wrong") from None
        if not isinstance(loaded, ec.EllipticCurvePrivateKey | rsa.RSAPrivateKey):
            raise CertificateError("the KSeF key must be an EC or RSA key")
        public = x509.load_pem_x509_certificate(certificate_pem).public_key()
        encoding = (serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        if public.public_bytes(*encoding) != loaded.public_key().public_bytes(*encoding):
            raise CertificateError("the key does not belong to the certificate")
        return cls(certificate_pem, loaded)

    def sign_auth_request(self, challenge: str, nip: str) -> bytes:
        """The signed ``AuthTokenRequest`` document for ``POST /auth/xades-signature``."""
        root = etree.fromstring(
            f'<AuthTokenRequest xmlns="{AUTH_NAMESPACE}">'
            f"<Challenge>{escape(challenge)}</Challenge>"
            f"<ContextIdentifier><Nip>{escape(nip)}</Nip></ContextIdentifier>"
            "<SubjectIdentifierType>certificateSubject</SubjectIdentifierType>"
            "</AuthTokenRequest>"
        )
        elliptic = isinstance(self.key, ec.EllipticCurvePrivateKey)
        signer = XAdESSigner(
            signature_algorithm="ecdsa-sha256" if elliptic else "rsa-sha256",
            digest_algorithm="sha256",
            c14n_algorithm=C14N,
        )
        signed = signer.sign(root, key=self.key, cert=self.certificate_pem.decode())
        return bytes(etree.tostring(signed, xml_declaration=True, encoding="utf-8"))
