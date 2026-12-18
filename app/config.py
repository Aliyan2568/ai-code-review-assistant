"""Application settings loaded from environment variables and .env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings, read from environment variables or the .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "AI Code Review Assistant"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"

    github_token: str = ""

    rate_limit_per_minute: int = 10  # review requests per client per minute; 0 = unlimited

    api_key: str = ""  # when set, clients must send it in the X-API-Key header


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance (read the environment once)."""
    return Settings()
