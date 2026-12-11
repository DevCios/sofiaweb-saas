from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

SANDBOX_API_URL = "https://api.sandbox.namecheap.com/xml.response"
PRODUCTION_API_URL = "https://api.namecheap.com/xml.response"


class NamecheapConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Sandbox by default: production must be switched on explicitly.
    NAMECHEAP_SANDBOX: bool = True
    NAMECHEAP_API_USER: str = ""
    NAMECHEAP_API_KEY: str = ""
    # Account that owns the domains; usually the same as NAMECHEAP_API_USER.
    NAMECHEAP_USERNAME: str = ""
    # Public IPv4 of VPS 1, whitelisted in the Namecheap account.
    NAMECHEAP_CLIENT_IP: str = ""
    # Optional comma-separated nameservers set at registration. Empty keeps
    # Namecheap's default DNS (phase 1: "solo dominio").
    NAMECHEAP_NAMESERVERS: str = ""
    NAMECHEAP_TIMEOUT_SECONDS: float = 60.0

    @property
    def api_url(self) -> str:
        return SANDBOX_API_URL if self.NAMECHEAP_SANDBOX else PRODUCTION_API_URL

    @property
    def username(self) -> str:
        return (self.NAMECHEAP_USERNAME or self.NAMECHEAP_API_USER).strip()

    @property
    def is_configured(self) -> bool:
        return bool(
            self.NAMECHEAP_API_USER.strip()
            and self.NAMECHEAP_API_KEY.strip()
            and self.NAMECHEAP_CLIENT_IP.strip()
        )

    @property
    def nameservers(self) -> list[str]:
        return [ns.strip().lower() for ns in self.NAMECHEAP_NAMESERVERS.split(",") if ns.strip()]


@lru_cache
def get_namecheap_config() -> NamecheapConfig:
    return NamecheapConfig()
