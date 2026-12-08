"""HTTP client for the real KSeF 2.0 API (TEST, DEMO, PROD), written against the official spec.

Safety by construction (owner's rules):
* **Sending is disabled** unless ``allow_send=True`` is passed explicitly, and nothing in the app
  does that. The send path exists and is covered by mocked tests only.
* Secrets (the KSeF token and the access/refresh tokens) are never logged and never put into an
  exception message.
* Read-only use: authenticate with the token, query purchase-invoice metadata, download XML.

Flow (docs/04-ksef.md): ``/auth/challenge`` -> RSA-OAEP encrypted ``token|timestampMs`` ->
``/auth/ksef-token`` -> poll ``/auth/rev2/{ref}`` -> ``/auth/token/redeem`` -> bearer
``accessToken`` (refreshed with ``/auth/token/refresh``).
"""

from __future__ import annotations

import base64
import contextlib
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from myinvoices.integrations.ksef.client import (
    FetchResult,
    KsefError,
    KsefRateLimitedError,
    ReceivedInvoice,
    SubmissionState,
    SubmissionStatus,
)
from myinvoices.integrations.ksef.crypto import (
    SessionEncryption,
    encrypt_ksef_token,
    public_key_from_certificate,
    sha256_base64,
)
from myinvoices.integrations.ksef.xades import KsefCertificate

BASE_URLS = {
    "test": "https://api-test.ksef.mf.gov.pl/v2",
    "demo": "https://api-demo.ksef.mf.gov.pl/v2",
    "prod": "https://api.ksef.mf.gov.pl/v2",
}
WINDOW_DAYS = 30  # query windows stay small: the span limit of a metadata query is not documented
PAGE_SIZE = 50
AUTH_POLL_ATTEMPTS = 30
RATE_LIMIT_RETRIES = 3  # automatic retries after HTTP 429
MAX_AUTOMATIC_WAIT = 120  # seconds; a longer Retry-After is reported instead of waited for
SUCCESS_CODE = 200


class KsefAuthError(KsefError):
    """Authentication failed (bad token, no permission, expired)."""


class KsefSendingDisabledError(KsefError):
    """Sending invoices is disabled in this client."""


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _describe(response: httpx.Response) -> str:
    """A short, secret-free description of an error response."""
    detail = ""
    try:
        body = response.json()
        status = body.get("status") if isinstance(body, dict) else None
        if isinstance(status, dict):
            detail = str(status.get("description", ""))
        elif isinstance(body, dict):
            detail = str(body.get("title") or body.get("detail") or "")
    except ValueError:
        pass
    return f"HTTP {response.status_code}" + (f": {detail[:200]}" if detail else "")


class HttpKsefClient:
    def __init__(
        self,
        environment: str,
        nip: str,
        token: str | None = None,
        *,
        certificate: KsefCertificate | None = None,
        http: httpx.Client | None = None,
        clock: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        allow_send: bool = False,
        min_interval: float = 0.25,
    ) -> None:
        if environment not in BASE_URLS:
            raise ValueError(f"unknown KSeF environment {environment!r}")
        if not token and certificate is None:
            raise ValueError("a KSeF token or certificate is required")
        self.environment = environment
        self._certificate = certificate
        self._nip = nip
        self._token = token
        self._http = http or httpx.Client(base_url=BASE_URLS[environment], timeout=30.0)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._sleep = sleep
        self._allow_send = allow_send
        self._min_interval = min_interval
        self._last_call = 0.0
        self._access: tuple[str, datetime] | None = None
        self._refresh: tuple[str, datetime] | None = None
        self._keys: dict[str, Any] = {}

    def __repr__(self) -> str:  # never expose secrets through repr
        return f"HttpKsefClient(environment={self.environment!r})"

    # -- plumbing ------------------------------------------------------------------------------
    def _request(
        self,
        method: str,
        path: str,
        *,
        bearer: str | None = None,
        extra_headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {bearer}"} if bearer else {}
        headers |= extra_headers or {}
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
            try:
                response = self._http.request(method, path, headers=headers, **kwargs)
            except httpx.HTTPError as error:
                raise KsefError(f"cannot reach KSeF: {type(error).__name__}") from error
            finally:
                self._last_call = time.monotonic()
            if response.status_code != 429:
                return response
            retry_after = int(response.headers.get("Retry-After", "60") or 60)
            if attempt == RATE_LIMIT_RETRIES or retry_after > MAX_AUTOMATIC_WAIT:
                raise KsefRateLimitedError(retry_after)
            self._sleep(retry_after)  # KSeF tells us how long to wait: honour it and try again
        raise KsefRateLimitedError(60)  # pragma: no cover - the loop always returns or raises

    @staticmethod
    def _json(response: httpx.Response, what: str) -> dict[str, Any]:
        if response.status_code >= 400:
            raise KsefError(f"{what} failed: {_describe(response)}")
        body = response.json()
        if not isinstance(body, dict):
            raise KsefError(f"{what} returned an unexpected response")
        return body

    def _public_key(self, usage: str) -> Any:
        if usage not in self._keys:
            response = self._request("GET", "/security/public-key-certificates")
            if response.status_code >= 400:
                raise KsefError(f"fetching the KSeF public key failed: {_describe(response)}")
            now = self._clock()
            for item in response.json():
                valid = _parse_time(item["validFrom"]) <= now <= _parse_time(item["validTo"])
                if valid and usage in item.get("usage", []):
                    try:
                        self._keys[usage] = public_key_from_certificate(item["certificate"])
                        break
                    except ValueError:
                        continue
            else:
                raise KsefError(f"KSeF published no usable RSA key for {usage}")
        return self._keys[usage]

    # -- authentication ------------------------------------------------------------------------
    def _start_authentication(self) -> dict[str, Any]:
        """Prove who we are: with the certificate when there is one, otherwise with the token."""
        challenge = self._json(self._request("POST", "/auth/challenge"), "auth challenge")
        if self._certificate is not None:
            signed = self._certificate.sign_auth_request(challenge["challenge"], self._nip)
            return self._json(
                self._request(
                    "POST",
                    "/auth/xades-signature",
                    content=signed,
                    extra_headers={"Content-Type": "application/xml"},
                ),
                "authentication",
            )
        assert self._token is not None  # noqa: S101 - guaranteed by __init__
        encrypted = encrypt_ksef_token(
            self._token, int(challenge["timestampMs"]), self._public_key("KsefTokenEncryption")
        )
        return self._json(
            self._request(
                "POST",
                "/auth/ksef-token",
                json={
                    "challenge": challenge["challenge"],
                    "contextIdentifier": {"type": "Nip", "value": self._nip},
                    "encryptedToken": encrypted,
                },
            ),
            "authentication",
        )

    def _authenticate(self) -> None:
        started = self._start_authentication()
        auth_token = started["authenticationToken"]["token"]
        reference = started["referenceNumber"]
        for _ in range(AUTH_POLL_ATTEMPTS):
            poll = self._request("GET", f"/auth/rev2/{reference}", bearer=auth_token)
            if poll.status_code == 404:  # older API versions (PROD) only know the earlier endpoint
                poll = self._request("GET", f"/auth/{reference}", bearer=auth_token)
            status = self._json(poll, "authentication status")["status"]
            if status["code"] == SUCCESS_CODE:
                break
            if status["code"] != 100:
                raise KsefAuthError(
                    f"authentication refused: {status.get('description', '')}"[:200]
                )
            self._sleep(1.0)
        else:
            raise KsefAuthError("authentication did not finish in time")
        tokens = self._json(
            self._request("POST", "/auth/token/redeem", bearer=auth_token), "token redeem"
        )
        self._store_tokens(tokens)

    def _store_tokens(self, body: dict[str, Any]) -> None:
        access = body["accessToken"]
        self._access = (access["token"], _parse_time(access["validUntil"]))
        refresh = body.get("refreshToken")
        if refresh:
            self._refresh = (refresh["token"], _parse_time(refresh["validUntil"]))

    def _access_token(self) -> str:
        now = self._clock()
        if self._access and self._access[1] - now > timedelta(seconds=60):
            return self._access[0]
        if self._refresh and self._refresh[1] - now > timedelta(seconds=60):
            response = self._request("POST", "/auth/token/refresh", bearer=self._refresh[0])
            if response.status_code < 400:
                self._store_tokens(response.json())
                return self._access[0] if self._access else ""
        self._authenticate()
        return self._access[0] if self._access else ""

    def _authorized(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        response = self._request(method, path, bearer=self._access_token(), **kwargs)
        if response.status_code == 401:  # token revoked or expired early: authenticate once more
            self._access = None
            self._refresh = None
            response = self._request(method, path, bearer=self._access_token(), **kwargs)
        return response

    # -- receiving (read-only) -----------------------------------------------------------------
    def fetch_purchase_invoices(self, since: datetime | None) -> FetchResult:
        now = self._clock()
        start = since or now - timedelta(days=WINDOW_DAYS)
        invoices: list[ReceivedInvoice] = []
        high_water_mark: datetime | None = None
        window_start = start
        while window_start < now:
            window_end = min(window_start + timedelta(days=WINDOW_DAYS), now)
            offset = 0
            while True:
                page = self._json(
                    self._authorized(
                        "POST",
                        "/invoices/query/metadata",
                        params={"pageOffset": offset, "pageSize": PAGE_SIZE, "sortOrder": "Asc"},
                        json={
                            "subjectType": "Subject2",
                            "dateRange": {
                                "dateType": "PermanentStorage",
                                "from": window_start.isoformat(),
                                "to": window_end.isoformat(),
                                "restrictToPermanentStorageHwmDate": True,
                            },
                        },
                    ),
                    "invoice query",
                )
                if page.get("isTruncated"):
                    raise KsefError("KSeF truncated the result; the query window is too large")
                for meta in page["invoices"]:
                    xml = self._download(meta["ksefNumber"])
                    invoices.append(
                        ReceivedInvoice(
                            meta["ksefNumber"],
                            _parse_time(meta["acquisitionDate"]),
                            xml,
                            stored_at=_parse_time(meta["permanentStorageDate"]),
                        )
                    )
                if page.get("permanentStorageHwmDate"):
                    high_water_mark = _parse_time(page["permanentStorageHwmDate"])
                if not page.get("hasMore"):
                    break
                offset += 1
            window_start = window_end
        return FetchResult(invoices, high_water_mark)

    def _download(self, ksef_number: str) -> bytes:
        response = self._authorized("GET", f"/invoices/ksef/{ksef_number}")
        if response.status_code >= 400:
            raise KsefError(f"downloading invoice failed: {_describe(response)}")
        return response.content

    # -- sending (disabled unless explicitly enabled) ---------------------------------------
    def submit_invoice(self, xml: bytes) -> str:
        if not self._allow_send:
            raise KsefSendingDisabledError("sending invoices to KSeF is disabled")
        encryption = SessionEncryption.create(self._public_key("SymmetricKeyEncryption"))
        session = self._json(
            self._authorized(
                "POST",
                "/sessions/online",
                json={
                    "formCode": {"systemCode": "FA (3)", "schemaVersion": "1-0E", "value": "FA"},
                    "encryption": {
                        "encryptedSymmetricKey": encryption.encrypted_key_b64,
                        "initializationVector": encryption.iv_b64,
                    },
                },
            ),
            "opening a session",
        )
        session_ref = session["referenceNumber"]
        encrypted = encryption.encrypt(xml)
        sent = self._json(
            self._authorized(
                "POST",
                f"/sessions/online/{session_ref}/invoices",
                json={
                    "invoiceHash": sha256_base64(xml),
                    "invoiceSize": len(xml),
                    "encryptedInvoiceHash": sha256_base64(encrypted),
                    "encryptedInvoiceSize": len(encrypted),
                    "encryptedInvoiceContent": base64.b64encode(encrypted).decode(),
                },
            ),
            "sending the invoice",
        )
        reference = f"{session_ref}/{sent['referenceNumber']}"
        # The invoice is already with KSeF: a failed close must not lose its reference (an
        # unclosed session expires by itself).
        with contextlib.suppress(KsefError):
            self._authorized("POST", f"/sessions/online/{session_ref}/close")
        return reference

    def get_submission_status(self, reference: str) -> SubmissionStatus:
        session_ref, _, invoice_ref = reference.partition("/")
        body = self._json(
            self._authorized("GET", f"/sessions/{session_ref}/invoices/{invoice_ref}"),
            "submission status",
        )
        status = body["status"]
        if status["code"] == SUCCESS_CODE and body.get("ksefNumber"):
            return SubmissionStatus(
                SubmissionState.ACCEPTED,
                ksef_number=body["ksefNumber"],
                acquired_at=_parse_time(body["acquisitionDate"])
                if body.get("acquisitionDate")
                else None,
            )
        if status["code"] >= 400:
            return SubmissionStatus(
                SubmissionState.REJECTED, reason=str(status.get("description", ""))[:300]
            )
        return SubmissionStatus(SubmissionState.PENDING)

    def get_upo(self, reference: str) -> bytes:
        session_ref, _, invoice_ref = reference.partition("/")
        response = self._authorized("GET", f"/sessions/{session_ref}/invoices/{invoice_ref}/upo")
        if response.status_code != 200 or not response.content:
            raise KsefError(f"no UPO yet (HTTP {response.status_code})")
        return response.content
