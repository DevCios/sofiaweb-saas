class LinodeDNSError(Exception):
    """Base error for the Linode DNS integration."""


class LinodeDNSConfigError(LinodeDNSError):
    """Raised when Linode DNS credentials or configuration are missing."""


class LinodeDNSAPIError(LinodeDNSError):
    """Raised when Linode DNS API returns an error."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code
