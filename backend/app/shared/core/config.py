"""Typed application settings loaded from environment variables.

All runtime configuration is read from ``ASSURA_*`` environment variables (or a
local ``.env`` file). Secrets are never read from source code.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="ASSURA_",
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Assura Backend"
    environment: Literal["local", "test", "pilot", "production"] = "local"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_file_path: Path = Field(
        default=Path("var/logs/assura.jsonl"),
        validation_alias=AliasChoices("ASSURA_LOG_FILE", "ASSURA_LOG_FILE_PATH"),
    )
    log_max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    log_backup_count: int = Field(default=5, ge=0)
    cors_origins: list[str] = Field(default_factory=list)

    # Database
    database_url: str = "postgresql+psycopg://assura:assura@localhost:5432/assura"
    database_echo: bool = False

    # Private file storage
    storage_root: Path = Path("var/storage")
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    max_document_pages: int = Field(default=200, gt=0)
    max_page_chars: int = Field(default=200_000, gt=0)

    # Extraction / OCR
    tesseract_cmd: str | None = None
    ocr_min_confidence: float = Field(default=0.45, ge=0, le=1)
    min_native_text_chars: int = Field(default=25, gt=0)
    pdf_render_dpi: int = Field(default=200, ge=72, le=600)

    # Structured LLM providers
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "qwen2.5:3b"
    ollama_max_retries: int = Field(default=0, ge=0, le=3)
    groq_api_key: SecretStr | None = None
    groq_model: str | None = None
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    llm_cloud_fallback_enabled: bool = False
    llm_timeout_seconds: float = Field(default=45.0, gt=0)
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    llm_retry_max_delay_seconds: float = Field(default=2.0, gt=0, le=10)

    # Sarvam
    sarvam_api_key: SecretStr | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_timeout_seconds: float = Field(default=45.0, gt=0)
    sarvam_min_confidence: float = Field(default=0.5, ge=0, le=1)
    sarvam_stt_model: str = "saaras:v4"
    sarvam_translation_model: str = "sarvam-translate:v1"
    sarvam_tts_model: str = "bulbul:v3"
    sarvam_tts_speaker: str = "shubh"

    # Background jobs
    jobs_enabled: bool = True
    job_poll_interval_seconds: float = Field(default=1.0, gt=0)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_lease_seconds: int = Field(default=300, ge=10)
    job_retry_backoff_seconds: float = Field(default=5.0, ge=0)

    # Product guardrails
    max_clauses_per_page: int = Field(default=40, ge=1, le=200)
    max_summary_clauses: int = Field(default=120, ge=1, le=500)

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        return value.upper()

    @field_validator("api_prefix")
    @classmethod
    def _normalise_prefix(cls, value: str) -> str:
        value = "/" + value.strip("/")
        return value if value != "/" else ""

    @model_validator(mode="after")
    def _validate_cloud_llm_mode(self) -> Settings:
        if self.llm_cloud_fallback_enabled and self.environment != "local":
            raise ValueError("Cloud LLM fallback is allowed only in local demo mode.")
        return self

    @property
    def is_test(self) -> bool:
        return self.environment == "test"


@lru_cache
def get_settings() -> Settings:
    """Return process-wide settings (cached)."""

    return Settings()
