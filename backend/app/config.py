from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./tutletrade.sqlite"
    market_cache_seconds: int = Field(default=900, gt=0)


@lru_cache
def settings() -> Settings:
    return Settings()
