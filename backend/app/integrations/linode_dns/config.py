from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class LinodeDNSConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    DNS_PROVIDER: Literal["linode", "powerdns"] = "powerdns"
    LINODE_API_URL: str = "https://api.linode.com/v4"
    LINODE_API_TOKEN: str = ""
    LINODE_DOMAIN_ID: int = 0
    LINODE_DOMAIN_NAME: str = "gon.pe"
    POWERDNS_PRIMARY_ZONE: str = "gon.pe."
    VPS2_PUBLIC_IPV4: str = "172.233.217.253"
    MAIL_PRIMARY_HOSTNAME: str = "mail.gon.pe."
    DMARC_RUA_EMAIL: str = "dmarc@gon.pe"
    LINODE_DNS_TIMEOUT_SECONDS: float = 20.0
    # SOA contact for customer domain zones created in Linode.
    LINODE_SOA_EMAIL: str = "hostmaster@gon.pe"
    # Nameservers customer domains are delegated to (comma separated; empty = Linode's).
    PLATFORM_NAMESERVERS: str = ""

    @property
    def base_url(self) -> str:
        return self.LINODE_API_URL.rstrip("/")

    @property
    def platform_nameservers(self) -> list[str]:
        """Canonical (trailing dot, lower case) platform nameservers."""
        default = "ns1.linode.com,ns2.linode.com,ns3.linode.com,ns4.linode.com,ns5.linode.com"
        out: list[str] = []
        for raw in (self.PLATFORM_NAMESERVERS.strip() or default).split(","):
            ns = raw.strip().lower().rstrip(".")
            if ns:
                out.append(f"{ns}.")
        return out

    @property
    def canonical_zone(self) -> str:
        zone = self.POWERDNS_PRIMARY_ZONE.strip().lower()
        return zone if zone.endswith(".") else f"{zone}."


@lru_cache
def get_linode_dns_config() -> LinodeDNSConfig:
    return LinodeDNSConfig()
