"""Application settings, loaded from environment variables and an optional .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Environment variables use the ``MYINVOICES_`` prefix."""

    model_config = SettingsConfigDict(env_prefix="MYINVOICES_", env_file=".env", extra="ignore")

    env: str = Field(default="dev", description="Deployment environment name")
    log_level: str = Field(default="INFO")
    log_json: bool = Field(default=True, description="JSON logs (False: console renderer)")
    data_dir: Path = Field(default=Path("data"), description="Database, secrets and exports")
    static_dir: Path = Field(
        default=Path(__file__).resolve().parents[3] / "frontend" / "static",
        description="Directory with the frontend assets (CSS, JS, fonts)",
    )
    demo_latency_ms: int = Field(
        default=350,
        ge=0,
        description="Prototype only: simulated latency of htmx partials, to judge loaders",
    )
    demo_mode: bool = Field(default=False, description="Use the seeded synthetic demo dataset")
    ksef_env: str = Field(
        default="fake",
        description="KSeF backend: fake (default), test, demo or prod. Real ones need opt-in.",
    )
    ksef_token: SecretStr | None = Field(
        default=None, description="KSeF token; only ever in the local .env, never logged"
    )
    ksef_cert_file: str | None = Field(
        default=None, description="KSeF certificate (.crt), relative to the data directory"
    )
    ksef_key_file: str | None = Field(
        default=None, description="Its encrypted private key, relative to the data directory"
    )
    ksef_key_password: SecretStr | None = Field(
        default=None, description="Password of the private key; only in the local .env"
    )
    ksef_nip: str | None = Field(default=None, description="NIP used as the KSeF context")
    ksef_allow_send: bool = Field(
        default=False,
        description="Allow sending invoices (TEST, or PROD from the production app)",
    )
    ksef_sync_on_start: bool = Field(
        default=True, description="Fetch purchase invoices from KSeF once when the app starts"
    )
    first_month: str = Field(
        default="2026-12",
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="First month settled in this app; earlier ones belong to the previous system",
    )
    version: str = Field(default="0.1.0", description="Build version, e.g. a git SHA")

    @property
    def demo_active(self) -> bool:
        """Demo mode is ignored in production: synthetic data must never reach the real database."""
        return self.demo_mode and self.env != "prod"

    @property
    def archive_dir(self) -> Path:
        """Documents by year and month; demo data gets its own folder, like the database."""
        return self.data_dir / ("archive-demo" if self.demo_active else "archive")

    @property
    def db_path(self) -> Path:
        """The SQLite file in the data directory (outside git). Demo mode uses its own file so
        synthetic data can never end up in the real database."""
        return self.data_dir / (
            "myinvoices-demo.sqlite3" if self.demo_active else "myinvoices.sqlite3"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
