"""Application settings. Every secret comes from the environment (or a local .env)."""

from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Hosted Postgres integrations expose either name, so accept both.
    database_url: str = Field(
        "sqlite:///./patients.db",
        validation_alias=AliasChoices("DATABASE_URL", "POSTGRES_URL"),
    )
    # Shared secret Vapi sends with every webhook. Empty means webhooks are refused.
    vapi_webhook_secret: str = ""
    # When set, /patients and /calls require it in the X-API-Key header.
    api_key: str = ""

    clinic_name: str = "Riverside Family Clinic"
    clinic_timezone: str = "America/New_York"

    # Shown on the dashboard. The Vapi *public* key is designed to be exposed in browsers.
    clinic_phone_number: str = ""
    vapi_public_key: str = ""
    vapi_assistant_id: str = ""

    # Set by Vercel at runtime; used only to catch a misconfigured database.
    vercel: str = ""

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, url: str) -> str:
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @model_validator(mode="after")
    def refuse_ephemeral_database(self) -> "Settings":
        # Vercel's disk is wiped between invocations, so SQLite there would lose patients.
        if self.vercel and self.database_url.startswith("sqlite"):
            raise ValueError("DATABASE_URL must point to Postgres when running on Vercel")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
