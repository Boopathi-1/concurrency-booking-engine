from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Concurrency-Safe Booking & Ticketing API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"

    # Security
    SECRET_KEY: str = "replace-this-with-a-secure-secret-key-in-production-min-32-chars-booking-engine"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 120

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./booking_local.db"
    POSTGRES_DB_URL: Optional[str] = "postgresql+asyncpg://postgres:postgres@localhost:5432/booking_db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"
    USE_FAKE_REDIS: bool = True  # Automatically falls back to fakeredis if Redis is offline

    # Booking & Concurrency Settings
    HOLD_DURATION_SECONDS: int = 300  # 5 minutes hold window
    REDIS_LOCK_TIMEOUT_SECONDS: int = 10  # Max distributed lock acquisition time
    RATE_LIMIT_PER_MINUTE: int = 120  # Rate limit per IP/User

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="allow",
    )


settings = Settings()
