from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class MailuConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    MAILU_API_URL: str = "http://10.50.0.2:8444/api/v1"
    MAILU_API_TOKEN: str = ""
    MAILU_PRIMARY_HOSTNAME: str = "mail.gon.pe"
    MAILU_DKIM_SELECTOR: str = "dkim"
    MAILU_TIMEOUT_SECONDS: float = 20.0

    @property
    def base_url(self) -> str:
        return self.MAILU_API_URL.rstrip("/")


@lru_cache
def get_mailu_config() -> MailuConfig:
    return MailuConfig()
