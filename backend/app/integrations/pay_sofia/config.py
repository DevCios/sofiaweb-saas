from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class PaySofiaConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    PAY_SOFIA_BASE_URL: str = "https://pay.sofiaerp.com"
    PAY_SOFIA_API_TOKEN: str = ""
    PAY_SOFIA_WEBHOOK_SECRET: str = ""
    PAY_SOFIA_ORGANIZATION_REF: str = "GONPE"
    PAY_SOFIA_PRODUCT_CODE: str = "GON_HOSTING"
    PAY_SOFIA_RETURN_URL_BASE: str = "https://gon.pe/payment/result"
    PAY_SOFIA_TIMEOUT_SECONDS: float = 15.0
    PAY_SOFIA_MAX_RETRIES: int = 2
    PAY_SOFIA_DEFAULT_EXPIRES_MINUTES: int = 1440

    @property
    def base_url(self) -> str:
        return self.PAY_SOFIA_BASE_URL.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.PAY_SOFIA_API_TOKEN.strip())


@lru_cache
def get_pay_sofia_config() -> PaySofiaConfig:
    return PaySofiaConfig()
