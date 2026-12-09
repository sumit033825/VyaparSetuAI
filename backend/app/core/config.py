from functools import lru_cache
import os
from pathlib import Path
from typing import List, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[3]
ROOT_ENV_PATH = ROOT_DIR / ".env"


def _resolve_env_file() -> str:
    override = os.environ.get("VYAPARSETU_ENV_FILE", "").strip()
    if override:
        p = Path(override)
        return str(p if p.is_absolute() else (ROOT_DIR / p).resolve())
    return str(ROOT_ENV_PATH)


class Settings(BaseSettings):
    """Application settings loaded from environment variables or root .env file."""

    model_config = SettingsConfigDict(
        env_file=_resolve_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "VyaparSetu AI"
    APP_ENV: str = "development"
    API_V1_PREFIX: str = "/api/v1"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    DATABASE_URL: str = ""
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10
    DB_CONNECT_TIMEOUT_SECONDS: int = 10
    DB_SSL_REQUIRED: bool = True
    DB_SSL_CA_FILE: Optional[str] = None

    # Phase 2: Upload, OCR & Deterministic Validation
    MAX_UPLOAD_SIZE_MB: int = 10
    UPLOAD_DIR: str = "uploads"
    TESSERACT_CMD: Optional[str] = None
    POPPLER_PATH: Optional[str] = None
    GST_ROUNDING_TOLERANCE: float = 2.0

    # Phase 3.4: Superlinked Inference Engine (SIE) & pgvector
    SIE_ENABLED: bool = True
    SIE_BASE_URL: str = ""
    SIE_API_KEY: Optional[str] = None
    SIE_EMBEDDING_MODEL: str = "BAAI/bge-m3"
    SIE_RERANKER_MODEL: str = "BAAI/bge-reranker-v2-m3"
    SIE_EMBEDDING_DIM: int = 1024
    SIE_TIMEOUT_SECONDS: float = 15.0

    # Phase 3.5: Agentic AI Investigation Engine (LLM Integration)
    LLM_ENABLED: bool = True
    LLM_PROVIDER: str = "openai"
    LLM_MODEL: str = "gpt-4o-mini"
    LLM_API_KEY: Optional[str] = None
    LLM_BASE_URL: Optional[str] = None
    LLM_TIMEOUT_SECONDS: float = 30.0

    # Phase 3.6: Financial Intelligence & Action Center
    HIGH_VALUE_PAYMENT_THRESHOLD_INR: float = 100000.0
    DUE_SOON_DAYS_DEFAULT: int = 7
    VENDOR_CONCENTRATION_PCT_DEFAULT: float = 40.0

    # Phase 4 M1/M2: Enterprise Authentication & Multi-Tenant Workspaces
    AUTH_REQUIRED: bool = True
    SUPABASE_URL: str = ""
    SUPABASE_JWT_AUDIENCE: str = "authenticated"
    SUPABASE_JWT_ALGORITHMS: str = "RS256,ES256"
    SUPABASE_JWKS_CACHE_TTL_SECONDS: int = 3600
    DB_APP_ROLE: Optional[str] = "vyaparsetu_app"
    MIGRATION_DATABASE_URL: Optional[str] = None
    STAGING_EXPECTED_PROJECT_REF: Optional[str] = None
    BLOCKED_DB_PROJECT_REFS: Optional[str] = None
    INVITATION_EXPIRY_HOURS: int = 72

    @property
    def supabase_jwt_algorithms_list(self) -> List[str]:
        return [
            alg.strip().upper()
            for alg in self.SUPABASE_JWT_ALGORITHMS.split(",")
            if alg.strip()
        ]

    def resolve_upload_dir(self) -> Path:
        """Resolve UPLOAD_DIR inside backend/ (never inside frontend public folders)."""
        raw = Path(self.UPLOAD_DIR.strip() or "uploads")
        if raw.is_absolute():
            return raw
        return (ROOT_DIR / "backend" / raw).resolve()

    def resolve_ssl_ca_path(self) -> Optional[Path]:
        """Resolve DB_SSL_CA_FILE relative to project root regardless of CWD."""
        if not self.DB_SSL_CA_FILE or not self.DB_SSL_CA_FILE.strip():
            return None

        raw_path = Path(self.DB_SSL_CA_FILE.strip())
        if raw_path.is_absolute():
            resolved = raw_path
        else:
            root_candidate = (ROOT_DIR / raw_path).resolve()
            backend_candidate = (ROOT_DIR / "backend" / raw_path).resolve()
            resolved = root_candidate if root_candidate.exists() else backend_candidate

        if not resolved.exists():
            raise FileNotFoundError(f"Configured DB_SSL_CA_FILE not found: {resolved}")
        return resolved

    @property
    def cors_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @field_validator("DB_POOL_SIZE", "DB_CONNECT_TIMEOUT_SECONDS")
    @classmethod
    def validate_positive_int(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Database pool size and timeout must be greater than 0")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
