from dataclasses import dataclass

from app.integrations.cyberpanel import CyberPanelClient
from app.integrations.mailu import MailuClient
from app.integrations.powerdns import PowerDnsClient
from app.integrations.wordpress import WordPressClient


@dataclass
class ProvisioningProviders:
    powerdns: PowerDnsClient
    cyberpanel: CyberPanelClient
    wordpress: WordPressClient
    mailu: MailuClient


def get_provisioning_providers() -> ProvisioningProviders:
    return ProvisioningProviders(
        powerdns=PowerDnsClient(),
        cyberpanel=CyberPanelClient(),
        wordpress=WordPressClient(),
        mailu=MailuClient(),
    )
