"""Typed application configuration using Pydantic Settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for DocuMind API and worker processes."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_name: str = "DocuMind"
    api_v1_prefix: str = "/api/v1"
    debug: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Security & JWT
    jwt_secret_key: str = Field(
        default="dev-insecure-secret-key-must-be-replaced-32bytes",
        min_length=32,
    )
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    cookie_secure: bool = False
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    csrf_cookie_name: str = "documind_csrf"
    refresh_cookie_name: str = "documind_refresh"
    csrf_header_name: str = "X-CSRF-Token"

    # Database
    database_url: str = "postgresql+asyncpg://documind_app:documind_app_dev@localhost:5432/documind"
    database_migrator_url: str = (
        "postgresql+asyncpg://documind_migrator:documind_migrator_dev@localhost:5432/documind"
    )
    database_pool_size: int = 10
    database_max_overflow: int = 10
    database_use_null_pool: bool = False

    # Redis & Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Object Storage (MinIO / S3)
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key_id: str = "documind_minio"
    s3_secret_access_key: str = "documind_minio_secret"
    s3_bucket_name: str = "documind-storage"
    s3_region: str = "us-east-1"
    s3_use_ssl: bool = False

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
