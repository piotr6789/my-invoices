# 04 — KSeF integration notes

Confidence tags: `verified` (read in official docs / confirmed by a working call) or `unverified`
(from third-party summaries; must be checked in Phase 4). Nothing below is verified yet.

## Facts gathered so far (2026-12-01, all `unverified`)
- KSeF 2.0 API with the FA(3) logical invoice structure; official docs are published by the Ministry
  of Finance on <https://ksef.podatki.gov.pl> (integrator pages).
- Three environments in a community mirror of the docs: TEST (`api-test.ksef.mf.gov.pl`, accepts FA(2)
  and FA(3)), DEMO (`api-demo.ksef.mf.gov.pl`, production-like) and PRD (`api.ksef.mf.gov.pl`,
  legally binding). Other sources list `ksef-test.mf.gov.pl` style hosts → **hostnames must be
  confirmed from the official docs before coding**.
- Authentication: (a) XAdES-signed challenge with a certificate, (b) KSeF token. Flow in SDKs:
  challenge → signature/token → status polling → access token redeem → refresh.
- Sending: online session with invoice encryption (symmetric key encrypted with the MF public
  key), per-invoice reference number, status polling, UPO (official receipt) afterwards.
- Receiving: metadata query (`POST /invoices/query/metadata`) and package export
  (`POST /invoices/exports`) are mentioned; fetching a single invoice by KSeF number as XML.
- Python SDK candidate: `ksef2` (PyPI) — maturity unknown.

## Open technical questions
- Rate limits and pagination of metadata queries; date semantics (issue vs. acceptance date) for
  incremental sync.
- KSeF number format and where the QR code (verification link) is built from.
- Offline/failure modes (KSeF downtime): do we need offline-mode invoices? Probably out of scope.
- Token permissions needed for reading purchase invoices and for issuing.

## Rules we follow
- Default `KSEF_ENV=fake` (in-memory fake client). Nothing is sent to any real KSeF environment until the
  owner says so; live TEST calls only with explicit go-ahead; PRODUCTION is the very last step
  (`KSEF_ENV=prod`, UI banner, confirmation).
- Secrets only in local `.env`/`data/`; never logged, never in the repo.
- Validate every outgoing XML against the official FA(3) XSD before sending.
- Contract tests use recorded, anonymized responses; live tests are opt-in and never run in CI.
