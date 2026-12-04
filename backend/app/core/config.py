from typing import List, Union
import json
import logging
import os
from pathlib import Path
from dotenv import load_dotenv
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Resolve the project backend folder explicitly so .env is loaded from backend/.env
# regardless of where the process is started from.
BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = BACKEND_DIR / ".env"

load_dotenv(dotenv_path=ENV_PATH, override=False)

if ENV_PATH.exists():
    os.environ.setdefault("GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", ""))
    os.environ.setdefault("GEMINI_MODEL", os.getenv("GEMINI_MODEL", "gemini-3.8-flash"))


class Settings(BaseSettings):
    PROJECT_NAME: str = "CodeCrew AI"
    API_V1_STR: str = "/api"

    # CORS Configuration
    CORS_ORIGINS: List[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, str) and v.startswith("["):
            return json.loads(v)
        return v

    # Database settings
    DATABASE_URL: str = "sqlite:///./codecrew.db"

    # LLM Settings
    LLM_PROVIDER: str = "gemini"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = ""
    LLM_MAX_RETRIES: int = 3
    LLM_RETRY_BASE_DELAY_SECONDS: float = 0.5
    LLM_RETRY_MAX_DELAY_SECONDS: float = 15.0

    # Gemini compatibility settings
    GEMINI_API_KEY: str = ""
    GEMINI_API_KEY_2: str = ""
    GEMINI_API_KEY_3: str = ""
    GEMINI_API_KEY_4: str = ""
    GEMINI_MODEL: str = "gemini-3.8-flash"
    # 300s: SSL handshake takes ~2s on this network; a 32768-token Developer Agent response
    # can take up to 3-5 minutes to stream. This is a bounded upper limit, not indefinite.
    GEMINI_TIMEOUT_SECONDS: float = 300.0
    GEMINI_MAX_OUTPUT_TOKENS: int = 32768

    # Test Execution Settings (Phase 4)
    TEST_EXECUTION_TIMEOUT_SECONDS: int = 60
    DEBUG_MAX_ITERATIONS: int = 3
    REVIEWER_MONITOR_ONLY: bool = True
    SELF_CORRECTION_DISABLED: bool = True

    # Retrieval-augmented generation settings
    RAG_CHROMA_PATH: str = "./rag_data/chroma"
    RAG_EMBEDDING_MODEL: str = "all-MiniLM-L6-v2"
    RAG_CHUNK_SIZE: int = 1200
    RAG_CHUNK_OVERLAP: int = 180
    RAG_TOP_K: int = 6
    RAG_RELEVANCE_THRESHOLD: float = 0.2
    RAG_MAX_CONTEXT_CHARS: int = 24000

    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()

if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY.strip():
    os.environ.setdefault("GEMINI_API_KEY", settings.GEMINI_API_KEY)

if settings.GEMINI_MODEL and settings.GEMINI_MODEL.strip():
    os.environ.setdefault("GEMINI_MODEL", settings.GEMINI_MODEL)

# Diagnostic log without printing key secrets
logger.info(
    "Configuration loaded for %s. LLM provider=%s, API key configured=%s",
    settings.PROJECT_NAME,
    settings.LLM_PROVIDER,
    bool((settings.LLM_API_KEY or settings.GEMINI_API_KEY).strip()),
)
