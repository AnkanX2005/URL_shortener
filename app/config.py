"""Central configuration.

Every tunable value lives here and can be overridden with an environment
variable (or a `.env` file). Example: `REDIRECT_STATUS=301` overrides
`redirect_status`.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- infrastructure -------------------------------------------------
    database_url: str = "sqlite:///./shortener.db"
    redis_url: str = "redis://localhost:6379/0"
    base_url: str = "http://localhost:8000"  # used to build the short links we return

    # --- redirect behaviour ---------------------------------------------
    redirect_status: int = 302  # 302 = count every click, 301 = browsers cache it

    # --- cache ----------------------------------------------------------
    cache_ttl_seconds: int = 3600
    negative_cache_ttl_seconds: int = 60

    # --- id generation --------------------------------------------------
    id_block_size: int = 1000  # how many IDs one app instance reserves at a time
    id_offset: int = 62**5  # makes the first code 6 characters long ("100000")

    # --- rate limiting (fixed window, per client IP) ---------------------
    create_rate_limit: int = 20
    redirect_rate_limit: int = 300
    rate_limit_window_seconds: int = 60
    trust_proxy_headers: bool = False  # True only when behind our own load balancer

    # --- click pipeline -------------------------------------------------
    click_queue_key: str = "clicks:queue"
    worker_batch_size: int = 500
    worker_poll_timeout: int = 1

    # --- startup --------------------------------------------------------
    auto_create_tables: bool = True  # dev convenience; in production run app.init_db once


@lru_cache
def get_settings() -> Settings:
    """Build Settings once and reuse it (reading env vars is not free)."""
    return Settings()
