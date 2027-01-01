"""Validated environment configuration for the application."""

from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_ANALYSIS_DEPTH = 16
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"


class Settings(BaseSettings):
    """Settings shared by the API, importer, and analysis worker."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./data/chess_tracker.db"
    stockfish_path: str = Field(default="stockfish", min_length=1)
    analysis_depth: int = Field(default=DEFAULT_ANALYSIS_DEPTH, ge=1, le=40)
    user_timezone: str = "UTC"
    import_user_agent: str = "ChessTracker/0.0.1 (contact: set-your-email@example.com)"
    llm_provider: Literal["mock", "openai", "groq"] = "mock"
    llm_api_key: SecretStr | None = None
    llm_model: str = Field(default=DEFAULT_GROQ_MODEL, min_length=1)
    llm_daily_budget_usd: Decimal = Field(default=Decimal("0"), ge=0, allow_inf_nan=False)
    groq_requests_per_day: int = Field(default=100, ge=1, le=100)
    groq_requests_per_minute: int = Field(default=10, ge=1, le=10)
    groq_tokens_per_minute: int = Field(default=8_000, ge=1, le=8_000)
    groq_tokens_per_day: int = Field(default=200_000, ge=1, le=200_000)


@lru_cache
def get_settings() -> Settings:
    """Read and validate settings once so bad configuration fails clearly."""
    return Settings()
