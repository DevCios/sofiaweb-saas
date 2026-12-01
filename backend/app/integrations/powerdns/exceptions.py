class PowerDnsError(Exception):
    """Base error for PowerDNS integration."""


class PowerDnsConfigError(PowerDnsError):
    """Raised when PowerDNS credentials are not configured."""


class PowerDnsAPIError(PowerDnsError):
    """Raised when PowerDNS returns a non-2xx error."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code
