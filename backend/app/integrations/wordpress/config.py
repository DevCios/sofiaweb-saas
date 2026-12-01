from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class WordPressRunnerConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    WP_RUNNER_API_URL: str = "http://10.50.0.2:8450"
    WP_RUNNER_API_TOKEN: str = ""
    WP_DEFAULT_LOCALE: str = "es_PE"
    WP_DEFAULT_TIMEZONE: str = "America/Lima"
    WP_SMTP_HOST: str = "mail.gon.pe"
    WP_SMTP_PORT: int = 587
    WP_RUNNER_TIMEOUT_SECONDS: float = 90.0

    @property
    def base_url(self) -> str:
        return self.WP_RUNNER_API_URL.rstrip("/")


@lru_cache
def get_wordpress_config() -> WordPressRunnerConfig:
    return WordPressRunnerConfig()
