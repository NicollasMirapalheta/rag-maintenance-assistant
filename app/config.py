"""Typed application settings, loaded from the environment or a .env file.

Every setting is read here and nowhere else — no scattered os.environ lookups.
Field names map to the upper-case keys documented in .env.example.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Providers -----------------------------------------------------------
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    # Exact model IDs — never append a date suffix, that returns 404.
    anthropic_model: str = "claude-sonnet-5"
    openai_fallback_model: str = "gpt-4.1"
    embedding_model: str = "text-embedding-3-small"

    # 1536 fits pgvector's 2000-dimension HNSW index limit; -large (3072) does not.
    embedding_dimensions: int = 1536

    # --- Database ------------------------------------------------------------
    database_url: str = ""

    # --- Retrieval -----------------------------------------------------------
    top_k: int = 5

    # Below this cosine similarity the LLM is never called and the API returns the
    # canonical refusal. Deterministic anti-hallucination; calibrated in Phase 5.
    score_floor: float = 0.35

    # --- OCR -----------------------------------------------------------------
    # Empty means "find tesseract on PATH", which is the container case.
    tesseract_cmd: str = ""
    ocr_languages: str = "eng+por"

    # --- App -----------------------------------------------------------------
    log_level: str = "INFO"
    enable_chaos_endpoint: bool = False


settings = Settings()
