"""A tiny in-process KSeF 2.0 server (httpx MockTransport) used to test the HTTP client.

It follows the official spec closely enough to verify what the client sends: it decrypts the KSeF
token and the session key with its own private key, so a wrong encryption fails the tests.
"""

import base64
import json
from datetime import UTC, datetime, timedelta

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.x509.oid import NameOID

from myinvoices.integrations.ksef.crypto import SessionEncryption

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
TOKEN = "SECRET-KSEF-TOKEN-VALUE"  # a fake secret; tests assert it never leaks
NIP = "1234563218"  # privacy-ignore


def make_certificate(key: rsa.RSAPrivateKey) -> str:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ksef-test")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(NOW - timedelta(days=30))
        .not_valid_after(NOW + timedelta(days=300))
        .sign(key, hashes.SHA256())
    )
    return base64.b64encode(certificate.public_bytes(serialization.Encoding.DER)).decode()


class MockKsef:
    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.certificate = make_certificate(self.key)
        self.calls: list[tuple[str, str]] = []
        self.auth_polls_before_success = 1
        self.auth_status_code = 200
        self.access_ttl = timedelta(minutes=15)
        self.invoices: list[dict] = []  # type: ignore[type-arg]
        self.xml: dict[str, bytes] = {}
        self.page_size_seen: list[int] = []
        self.query_bodies: list[dict] = []  # type: ignore[type-arg]
        self.truncated = False
        self.hwm = NOW
        self.fail_with: tuple[str, int] | None = None  # (path prefix, status)
        self.fail_times: int | None = None  # fail only this many times, then recover
        self.reject_next_access_token = False
        self.decrypted_token: str | None = None
        self.sent_invoices: list[bytes] = []
        self.invoice_status_code = 200
        self.issued_access = 0
        self.rev2_available = True
        self._polls = 0

    def client(self, **kwargs) -> httpx.Client:  # type: ignore[no-untyped-def]
        return httpx.Client(
            transport=httpx.MockTransport(self.handle), base_url="https://mock.invalid/v2", **kwargs
        )

    def _decrypt(self, b64: str) -> bytes:
        oaep = padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None
        )
        return self.key.decrypt(base64.b64decode(b64), oaep)

    def _json(self, data: object, status: int = 200) -> httpx.Response:
        return httpx.Response(status, json=data)

    def _tokens(self) -> dict:  # type: ignore[type-arg]
        self.issued_access += 1
        valid = (NOW + self.access_ttl).isoformat()
        return {
            "accessToken": {"token": f"access-{self.issued_access}", "validUntil": valid},
            "refreshToken": {
                "token": "refresh-1",
                "validUntil": (NOW + timedelta(days=7)).isoformat(),
            },
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v2")
        self.calls.append((request.method, path))
        if self.fail_with and path.startswith(self.fail_with[0]) and self.fail_times != 0:
            if self.fail_times is not None:
                self.fail_times -= 1
            status = self.fail_with[1]
            headers = {"Retry-After": "7"} if status == 429 else {}
            return httpx.Response(status, json={"status": {"description": "boom"}}, headers=headers)
        auth = request.headers.get("Authorization", "")

        if path == "/security/public-key-certificates":
            now = NOW
            return self._json(
                [
                    {
                        "certificate": self.certificate,
                        "validFrom": (now - timedelta(days=1)).isoformat(),
                        "validTo": (now + timedelta(days=100)).isoformat(),
                        "usage": ["KsefTokenEncryption", "SymmetricKeyEncryption"],
                    }
                ]
            )
        if path == "/auth/challenge":
            return self._json(
                {
                    "challenge": "c" * 36,
                    "timestamp": NOW.isoformat(),
                    "timestampMs": int(NOW.timestamp() * 1000),
                    "clientIp": "127.0.0.1",
                }
            )
        if path == "/auth/ksef-token":
            body = json.loads(request.content)
            self.decrypted_token = self._decrypt(body["encryptedToken"]).decode()
            assert body["contextIdentifier"] == {"type": "Nip", "value": NIP}
            return self._json(
                {
                    "referenceNumber": "r" * 36,
                    "authenticationToken": {"token": "auth-temp", "validUntil": NOW.isoformat()},
                }
            )
        if path.startswith("/auth/rev2/") and not self.rev2_available:
            return httpx.Response(404, json={"status": {"description": "not found"}})
        if path.startswith("/auth/rev2/") or (
            path.startswith("/auth/") and len(path.rsplit("/", 1)[-1]) == 36
        ):
            assert auth == "Bearer auth-temp"
            self._polls += 1
            in_progress = self._polls <= self.auth_polls_before_success
            code = 100 if in_progress else self.auth_status_code
            return self._json({"status": {"code": code, "description": "status text"}})
        if path == "/auth/token/redeem":
            assert auth == "Bearer auth-temp"
            return self._json(self._tokens())
        if path == "/auth/token/refresh":
            assert auth == "Bearer refresh-1"
            body = self._tokens()
            return self._json({"accessToken": body["accessToken"]})

        if self.reject_next_access_token:
            self.reject_next_access_token = False
            return httpx.Response(401, json={"status": {"description": "expired"}})
        assert auth.startswith("Bearer access-"), auth

        if path == "/invoices/query/metadata":
            self.page_size_seen.append(int(request.url.params["pageSize"]))
            offset = int(request.url.params["pageOffset"])
            self.query_bodies.append(json.loads(request.content))
            pages = [self.invoices[i : i + 2] for i in range(0, max(len(self.invoices), 1), 2)]
            current = pages[offset] if offset < len(pages) else []
            return self._json(
                {
                    "hasMore": offset + 1 < len(pages),
                    "isTruncated": self.truncated,
                    "permanentStorageHwmDate": self.hwm.isoformat(),
                    "invoices": current,
                }
            )
        if path.startswith("/invoices/ksef/"):
            number = path.rsplit("/", 1)[-1]
            return httpx.Response(200, content=self.xml[number])

        if path == "/sessions/online":
            body = json.loads(request.content)
            assert body["formCode"] == {
                "systemCode": "FA (3)", "schemaVersion": "1-0E", "value": "FA"
            }  # fmt: skip
            key = self._decrypt(body["encryption"]["encryptedSymmetricKey"])
            iv = base64.b64decode(body["encryption"]["initializationVector"])
            self._session = SessionEncryption(key, iv, "", "")
            return self._json({"referenceNumber": "s" * 36, "validUntil": NOW.isoformat()})
        if path.endswith("/invoices") and path.startswith("/sessions/online/"):
            body = json.loads(request.content)
            plain = self._session.decrypt(base64.b64decode(body["encryptedInvoiceContent"]))
            self.sent_invoices.append(plain)
            assert body["invoiceSize"] == len(plain)
            return self._json({"referenceNumber": "i" * 36})
        if path.endswith("/close"):
            return httpx.Response(204)
        if path.startswith("/sessions/") and path.endswith("/upo"):
            if self.invoice_status_code != 200:
                return httpx.Response(404)
            return httpx.Response(200, content=b"<Potwierdzenie/>")
        if path.startswith("/sessions/") and "/invoices/" in path:
            return self._json(
                {
                    "status": {"code": self.invoice_status_code, "description": "ok"},
                    "ksefNumber": "N" * 35 if self.invoice_status_code == 200 else None,
                    "acquisitionDate": NOW.isoformat(),
                }
            )
        return httpx.Response(404, json={"status": {"description": "unknown path"}})


def metadata(number: str, acquired: datetime, stored: datetime) -> dict:  # type: ignore[type-arg]
    return {
        "ksefNumber": number,
        "acquisitionDate": acquired.isoformat(),
        "permanentStorageDate": stored.isoformat(),
    }
