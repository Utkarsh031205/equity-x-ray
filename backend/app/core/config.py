"""Environment-based configuration. Nothing secret is hard-coded; see .env.example."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # blank values in .env mean "use the default"
    )

    app_env: str = "development"
    database_url: str = "postgresql+psycopg://localhost:5432/equityxray"

    # ---- Gemini (the single LLM provider) -------------------------------------------------------
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    gemini_temperature: float = 0.2
    # Thinking budget for Gemini 2.5 models: 0 disables thinking (saves tokens); -1 = model default.
    gemini_thinking_budget: int = 0
    # Thinking level for Gemini 3+ models (minimal|low|medium|high); empty = model default.
    gemini_thinking_level: str = "low"
    gemini_timeout_seconds: int = 90
    gemini_max_output_tokens: int = 4096

    # ---- Quota management (set these from YOUR AI Studio quota page; not Google's defaults) -----
    llm_max_concurrency: int = 1
    llm_requests_per_minute: int = 8
    llm_daily_request_budget: int = 200
    llm_max_retries: int = 3
    llm_backoff_base_seconds: float = 4.0
    embedding_requests_per_minute: int = 30
    embedding_daily_request_budget: int = 500
    embedding_batch_size: int = 50

    # ---- Agents -----------------------------------------------------------------------------------
    agent_max_iterations: int = 2
    assistant_max_iterations: int = 4
    prompt_version: str = "2026.11.1"

    # ---- Storage & uploads ------------------------------------------------------------------------
    storage_dir: Path = BACKEND_DIR / "storage"
    max_upload_mb: int = 50
    max_pdf_pages: int = 1500

    # ---- HTTP -------------------------------------------------------------------------------------
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])
    api_rate_limit_per_minute: int = 240
    # If set, every /api request must carry `Authorization: Bearer <token>` (the Next.js proxy adds it).
    api_access_token: SecretStr | None = None

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value().strip())

    @property
    def upload_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def agent_cache_dir(self) -> Path:
        return self.storage_dir / "agent_cache"

    @property
    def report_dir(self) -> Path:
        return self.storage_dir / "reports"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    for d in (s.storage_dir, s.upload_dir, s.agent_cache_dir, s.report_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
