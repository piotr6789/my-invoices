# Security review (Phase 8)

Scope: a private, local-first app on the owner's machine. The threat model is accidental exposure
(wrong port binding, leaked secrets, data in git) and hostile content that arrives through KSeF
invoice fields, not an internet-facing service.

| Area | State | Evidence |
|---|---|---|
| Network exposure | Published only on `127.0.0.1` (prod :8000, dev :8001); Prometheus, Grafana and Loki run in the separate monitoring hub (also localhost only), which scrapes `/metrics` over the shared `monitoring` Docker network | `deploy/docker-compose.yml`, `docker ps` |
| Browser hardening | CSP (`script-src 'self'`, no framing, `object-src 'none'`), `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, COOP/CORP; no inline scripts or handlers | `web/security.py`, `tests/integration/test_security_headers.py` |
| XSS | Jinja2 autoescape; CSP as a second layer; KSeF-supplied text is only ever rendered escaped | templates, CSP test |
| Secrets | KSeF token only in the local `.env`; never logged; `SecretStr` in settings; gitleaks in CI | `config.py`, `security.yml` |
| Data in git | Privacy guard (pre-commit and CI) blocks NIPs, accounts and real names | `scripts/privacy_check.py` |
| Dependencies | `pip-audit` on the locked set in CI (clean at the time of writing) | `security.yml` |
| KSeF writes | Send path disabled; default `KSEF_ENV=fake`; production needs explicit config | `CLAUDE.md` section 4 |
| Backups | Daily verified SQLite backups, 14 kept, restore keeps the previous database | `services/backup.py` |
| Inputs | Query parameters validated (year, period, view); beacon endpoint size- and value-limited | route tests |

## Known limits and decisions

- No authentication: the app trusts the local machine. If it is ever exposed beyond localhost, a
  login layer is required first (add an ADR before doing so).
- `style-src 'unsafe-inline'` is kept because the design system sets CSS custom properties through
  `style` attributes; scripts stay strictly same-origin.
- Backups live next to the database (`data/backups`). Copying them off the machine is the owner's
  call; they contain every invoice and contractor.
