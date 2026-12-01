# ADR-0004: A thin own KSeF client behind an interface, with a fake by default

- Status: accepted (2026-12-01)

## Context
KSeF 2.0 offers an official OpenAPI spec and official SDKs for C# and Java only. A community Python SDK exists
but its maturity and security posture are unknown, and the integration handles a tax secret and legally binding
sends.

## Decision
- Define a `KsefClient` protocol covering exactly what the app needs: authenticate, send an invoice and poll its
  status, fetch purchase-invoice metadata and XML, fetch the UPO. Implementations: `FakeKsefClient` (default, in
  memory, used by tests and the demo) and later an `HttpKsefClient` written with `httpx` and `cryptography`
  against the official spec (about a dozen endpoints).
- The environment (`fake`, `test`, `demo`, `prod`) is configuration; anything other than `fake` is an explicit
  opt-in, shown in the UI, and PROD is the last step of the roadmap.
- Contract tests replay recorded, anonymized responses (respx); live tests are opt-in (`-m live`) and never run
  in CI.
- FA(3) XML is built by our own builder and validated against the vendored official XSD plus KSeF's technical
  rules before any send.

## Alternatives considered
- Community Python SDK: less code, but opaque security and maintenance, and we still need a fake behind an
  interface.
- Porting the official C# or Java client: far more than we need.

## Consequences
We own about a dozen HTTP calls, the token encryption (RSA-OAEP) and the AES session encryption. All are small,
specified precisely in the official docs and unit-testable with known vectors.
