"""Application settings from the environment (docs/contracts.md section 4).

Every field name is the lowercase form of its environment variable. Values come from the
process environment first, then from the repo-root ``.env`` if it exists. The module imports
without any ``.env`` so tests, ruff and CI can import the app.
"""

from __future__ import annotations

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]

LOCAL_DATABASE_URL = "postgresql+psycopg://eifozol:eifozol-dev@127.0.0.1:5433/eifozol"


def _split_csv(value: object) -> object:
    """Accept ``A,B,C`` (env style) as well as an already parsed list."""
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    database_url: str = LOCAL_DATABASE_URL
    test_database_url: str | None = None
    redis_url: str = "redis://localhost:6379/0"

    # HMAC key for device tokens. Empty means token issuing/verification is refused.
    jwt_secret: str = ""
    # Bearer token for POST /v1/ingest/files. Empty means every ingest request is rejected.
    ingest_token: str = ""

    raw_archive_dir: Path = REPO_ROOT / "data" / "raw"
    enabled_scrapers: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "SHUFERSAL",
            "RAMI_LEVY",
            "YOHANANOF",
            "VICTORY_NEW_SOURCE",
            "YAYNO_BITAN_AND_CARREFOUR",
            "MAHSANI_ASHUK_NEW_SOURCE",
        ]
    )
    scrape_interval_minutes: int = Field(default=60, ge=1)
    scraper_sink: Literal["local", "upload"] = "local"
    upload_url: str = "https://api.example.com/v1/ingest/files"

    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    missing_item_penalty: Decimal = Decimal("25.00")
    default_radius_km: float = Field(default=10.0, gt=0, le=50)

    @field_validator("enabled_scrapers", "cors_origins", mode="before")
    @classmethod
    def _parse_csv_list(cls, value: object) -> object:
        return _split_csv(value)

    @field_validator("enabled_scrapers")
    @classmethod
    def _upper_scrapers(cls, value: list[str]) -> list[str]:
        return [name.upper() for name in value]

    @field_validator("scraper_sink", mode="before")
    @classmethod
    def _lower_sink(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("test_database_url", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
