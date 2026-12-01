# ADR-0001: Tech stack

- Status: accepted (2026-12-01)

## Context
A private single-user invoicing app that must look polished, feel instant, run in Docker on a
Windows machine and double as a portfolio piece. The owner knows .NET/Angular and chose Python.
An earlier project (`my-portfolio`) already validated a stack and workflow.

## Decision
Python 3.13 managed with uv; FastAPI; server-rendered Jinja2 + HTMX; plain-CSS design tokens and
server-rendered SVG charts (no Node toolchain); SQLAlchemy 2 + Alembic + SQLite; Pydantic v2;
httpx; structlog; Prometheus metrics; pytest, hypothesis, respx; ruff and mypy `--strict`.

## Alternatives considered
- SPA (Angular/React) + API: familiar to the owner, but doubles tooling and slows first paint for
  a single-user local app.
- Django: batteries included, but heavier and less aligned with the typed, layered design wanted here.
- PostgreSQL: unnecessary for one user; SQLite is trivially backed up.

## Consequences
Fast, simple deployment (one container). Rich client interactions are limited to what HTMX and small
vanilla JS can do, which is enough for forms, live totals and partial refreshes.
