# syntax=docker/dockerfile:1.7

# ---- builder: resolve and install locked dependencies with uv -------------------------------
FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12.2 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --no-dev

COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable

# ---- runtime: minimal, non-root --------------------------------------------------------------
FROM python:3.13-slim AS runtime
ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="myinvoices" \
      org.opencontainers.image.version="${APP_VERSION}"
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MYINVOICES_DATA_DIR=/app/data \
    MYINVOICES_STATIC_DIR=/app/static \
    MYINVOICES_VERSION=${APP_VERSION}

RUN useradd --system --uid 10001 --home-dir /app app \
    && mkdir -p /app/data && chown -R app:app /app/data
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY frontend/static /app/static

USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/ready', timeout=2)"]

CMD ["uvicorn", "--factory", "myinvoices.main:create_app", "--host", "0.0.0.0", "--port", "8000"]
