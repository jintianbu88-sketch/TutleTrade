from functools import lru_cache
from os import environ
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


ProviderName = Literal["akshare", "akshare_tencent", "hithink"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./tutletrade.sqlite"
    daily_sync_enabled: bool = True
    catchup_days: int = Field(default=14, ge=0, le=30)
    market_provider: ProviderName = "akshare"
    hithink_finance_api_key: SecretStr | None = None
    market_cache_seconds: int = Field(default=900, gt=0)


@lru_cache
def settings() -> Settings:
    return Settings(_env_file=environ.get("TUTLE_ENV_FILE", ".env"))
