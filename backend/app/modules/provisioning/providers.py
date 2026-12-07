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


def get_provisioning_providers() -> ProvisioningProviders:
    dns_provider = get_linode_dns_config().DNS_PROVIDER
    if dns_provider == "linode":
        dns_client: PowerDnsClient | LinodeDNSClient = LinodeDNSClient()
    elif dns_provider == "powerdns":
        dns_client = PowerDnsClient()
    else:
        raise ValueError("DNS_PROVIDER debe ser 'linode' o 'powerdns'.")
    return ProvisioningProviders(
        powerdns=dns_client,
        cyberpanel=CyberPanelClient(),
        wordpress=WordPressClient(),
        mailu=MailuClient(),
    )
