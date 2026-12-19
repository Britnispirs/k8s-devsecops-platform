"""Application configuration loaded from environment variables."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False, extra="ignore")

    app_env: str = Field(default="dev", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    public_base_url: str = Field(default="http://localhost:8080", alias="PUBLIC_BASE_URL")
    enable_docs: bool = Field(default=True, alias="ENABLE_DOCS")

    database_url: str = Field(
        default="postgresql://shortlink:example-only@localhost:5432/shortlink",
        alias="DATABASE_URL",
    )
    db_pool_min_size: int = Field(default=1, ge=1, le=20, alias="DB_POOL_MIN_SIZE")
    db_pool_max_size: int = Field(default=8, ge=1, le=50, alias="DB_POOL_MAX_SIZE")

    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    redis_queue_key: str = Field(default="shortlink:clicks", alias="REDIS_QUEUE_KEY")
    redis_dlq_key: str = Field(default="shortlink:clicks:dlq", alias="REDIS_DLQ_KEY")

    code_length: int = Field(default=7, ge=4, le=16, alias="CODE_LENGTH")
    max_url_length: int = Field(default=2048, ge=64, le=8192, alias="MAX_URL_LENGTH")
    ip_hash_salt: str = Field(default="dev-local-salt-change-in-prod", alias="IP_HASH_SALT")

    worker_metrics_port: int = Field(default=9100, ge=1024, le=65535, alias="WORKER_METRICS_PORT")
    worker_poll_timeout_s: int = Field(default=2, ge=1, le=30, alias="WORKER_POLL_TIMEOUT_S")
    worker_max_retries: int = Field(default=3, ge=1, le=10, alias="WORKER_MAX_RETRIES")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
