from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class PowerDnsConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    POWERDNS_API_URL: str = "http://10.50.0.2:8081/api/v1"
    POWERDNS_API_KEY: str = ""
    POWERDNS_SERVER_ID: str = "localhost"
    POWERDNS_PRIMARY_ZONE: str = "gon.pe."
    VPS2_PUBLIC_IPV4: str = "172.233.217.253"
    MAIL_PRIMARY_HOSTNAME: str = "mail.gon.pe."
    DMARC_RUA_EMAIL: str = "dmarc@gon.pe"
    POWERDNS_TIMEOUT_SECONDS: float = 15.0
    # Nameservers customer domains are delegated to (comma separated; empty = default).
    PLATFORM_NAMESERVERS: str = ""

    @property
    def base_url(self) -> str:
        return self.POWERDNS_API_URL.rstrip("/")

    @property
    def platform_nameservers(self) -> list[str]:
        """Canonical (trailing dot, lower case) platform nameservers."""
        out: list[str] = []
        for raw in (self.PLATFORM_NAMESERVERS.strip() or "ns1.gon.pe,ns2.gon.pe").split(","):
            ns = raw.strip().lower().rstrip(".")
            if ns:
                out.append(f"{ns}.")
        return out

    @property
    def canonical_zone(self) -> str:
        z = self.POWERDNS_PRIMARY_ZONE.strip().lower()
        return z if z.endswith(".") else f"{z}."


@lru_cache
def get_powerdns_config() -> PowerDnsConfig:
    return PowerDnsConfig()
