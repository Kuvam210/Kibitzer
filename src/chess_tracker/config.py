"""Validated environment configuration for the application."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_ANALYSIS_DEPTH = 16


class Settings(BaseSettings):
    """Settings shared by the API, importer, and analysis worker."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./data/chess_tracker.db"
    stockfish_path: str = Field(default="stockfish", min_length=1)
    analysis_depth: int = Field(default=DEFAULT_ANALYSIS_DEPTH, ge=1, le=40)
    user_timezone: str = "UTC"
    import_user_agent: str = "ChessTracker/0.0.1 (contact: set-your-email@example.com)"
    llm_provider: str = "mock"
    llm_api_key: str | None = None
    llm_daily_budget_usd: float = Field(default=0, ge=0)


@lru_cache
def get_settings() -> Settings:
    """Read and validate settings once so bad configuration fails clearly."""
    return Settings()
