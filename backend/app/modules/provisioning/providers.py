from dataclasses import dataclass

from app.integrations.cyberpanel import CyberPanelClient
from app.integrations.linode_dns import LinodeDNSClient, get_linode_dns_config
from app.integrations.mailu import MailuClient
from app.integrations.powerdns import PowerDnsClient
from app.integrations.wordpress import WordPressClient


@dataclass
class ProvisioningProviders:
    powerdns: PowerDnsClient | LinodeDNSClient
    cyberpanel: CyberPanelClient
    wordpress: WordPressClient
    mailu: MailuClient


DnsClient = PowerDnsClient | LinodeDNSClient


def get_dns_client() -> DnsClient:
    """The authoritative DNS the platform writes to (DNS_PROVIDER)."""
    dns_provider = get_linode_dns_config().DNS_PROVIDER
    if dns_provider == "linode":
        return LinodeDNSClient()
    if dns_provider == "powerdns":
        return PowerDnsClient()
    raise ValueError("DNS_PROVIDER debe ser 'linode' o 'powerdns'.")


def dns_client_configured(client: DnsClient) -> bool:
    if isinstance(client, LinodeDNSClient):
        return bool(client.config.LINODE_API_TOKEN.strip())
    return bool(client.config.POWERDNS_API_KEY.strip())


def get_provisioning_providers() -> ProvisioningProviders:
    return ProvisioningProviders(
        powerdns=get_dns_client(),
        cyberpanel=CyberPanelClient(),
        wordpress=WordPressClient(),
        mailu=MailuClient(),
    )
