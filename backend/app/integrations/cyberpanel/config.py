from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class CyberPanelConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    CYBERPANEL_API_URL: str = "https://10.50.0.2:8090"
    CYBERPANEL_ADMIN_USER: str = "admin"
    CYBERPANEL_ADMIN_PASS: str = ""
    CYBERPANEL_API_TOKEN: str = ""
    CYBERPANEL_DEFAULT_PACKAGE: str = "Default"
    CYBERPANEL_PHP_VERSION: str = "PHP 8.2"
    CYBERPANEL_VERIFY_TLS: bool = False  # Over WireGuard private interface with self-signed panel cert
    CYBERPANEL_TIMEOUT_SECONDS: float = 30.0

    @property
    def base_url(self) -> str:
        return self.CYBERPANEL_API_URL.rstrip("/")


@lru_cache
def get_cyberpanel_config() -> CyberPanelConfig:
    return CyberPanelConfig()
