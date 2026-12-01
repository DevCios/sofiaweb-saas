import asyncio
import ipaddress
import socket
from typing import Awaitable, Callable

DEFAULT_DNSBL_ZONES: tuple[str, ...] = (
    "zen.spamhaus.org",
    "b.barracudacentral.org",
    "bl.spamcop.net",
    "dnsbl.sorbs.net",
)

ResolverFn = Callable[[str], Awaitable[bool]]


async def _default_dns_lookup(hostname: str) -> bool:
    """Returns True if A record exists (meaning IP is listed in the DNSBL)."""
    loop = asyncio.get_running_loop()
    try:
        await loop.getaddrinfo(hostname, None, family=socket.AF_INET)
        return True
    except socket.gaierror:
        return False


def reverse_ipv4(ip_str: str) -> str:
    ip = ipaddress.IPv4Address(ip_str.strip())
    return ".".join(reversed(str(ip).split(".")))


async def check_ip_dnsbl(
    ip_str: str,
    *,
    zones: tuple[str, ...] = DEFAULT_DNSBL_ZONES,
    resolver: ResolverFn = _default_dns_lookup,
) -> dict[str, object]:
    rev = reverse_ipv4(ip_str)
    listed_on: list[str] = []
    for zone in zones:
        query = f"{rev}.{zone}"
        if await resolver(query):
            listed_on.append(zone)
    return {
        "ip": ip_str,
        "clean": len(listed_on) == 0,
        "listed_on": listed_on,
        "checked_zones": list(zones),
    }
