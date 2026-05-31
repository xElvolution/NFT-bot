from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config.schema import AppConfig


class Settings(BaseSettings):
    """Environment-layer settings. YAML config sits on top of these (see `get_config`)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"

    trading_mode: str | None = None  # overrides yaml `trading.mode` if set

    database_url: str = Field(default="postgresql+psycopg://nftarb:change-me@localhost:5432/nftarb")
    redis_url: str = "redis://localhost:6379/0"

    reservoir_api_key: str = ""
    reservoir_base_url: str = "https://api.reservoir.tools"
    reservoir_ws_url: str = "wss://ws.reservoir.tools"

    opensea_api_key: str = ""
    opensea_base_url: str = "https://api.opensea.io"

    blur_api_key: str = ""

    wallet_address: str | None = None
    wallet_private_key: str | None = None
    rpc_url: str | None = None

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    api_host: str = "0.0.0.0"
    api_port: int = 8000

    config_path: str = "app/config/config.yaml"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


@lru_cache(maxsize=1)
def get_config() -> AppConfig:
    settings = get_settings()
    path = Path(settings.config_path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found at {path.resolve()}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg = AppConfig.model_validate(raw)
    # Env var wins over YAML for trading mode.
    if settings.trading_mode:
        cfg.trading.mode = settings.trading_mode.lower()
    return cfg


def reload_config() -> AppConfig:
    """Drop the cached config so the next get_config() re-reads from disk."""
    get_config.cache_clear()
    return get_config()
