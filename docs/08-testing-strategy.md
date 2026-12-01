# 08 — Testing strategy

Goal: trust every number on screen and every invoice that leaves the machine.

| Level | Location | Scope | Tools |
|---|---|---|---|
| Unit | `tests/unit/` | domain math, value types, parsers | pytest |
| Property | `tests/unit/` | invariants (totals, rounding, booking idempotency, revision diff) | hypothesis |
| Integration | `tests/integration/` | services + SQLite (tmp), API via `TestClient`, HTMX partials | pytest, httpx |
| Contract | `tests/contract/` | KSeF client against recorded/mocked responses; FA(3) XML validated against the official XSD | respx, lxml |
| Golden | `tests/golden/` | known inputs → expected FA(3) XML and PDF text; full monthly scenario → expected obligations | pytest |
| E2E browser | `tests/e2e/` | monthly ritual in a real browser against the Docker image | Playwright |
| Smoke | CI | Docker image starts, `/ready` green, key pages 200 | curl/pytest |
| Perf / UX | CI | Lighthouse budgets (LCP/INP/CLS), visual regression snapshots | Lighthouse CI, Playwright |
| Live KSeF | opt-in marker | real TEST environment round trip; never in CI | pytest `-m live` |
| Mutation (later) | nightly/manual | verify the tax/invoice math tests actually bite | mutmut |

Rules: no network in default tests; time injected; fixtures anonymized; every bug fix starts with a
failing test; coverage gates 85% overall and 95% for `domain/` and `integrations/ksef/` parsers/builders.
