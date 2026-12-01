from typing import Any


class PaySofiaError(Exception):
    """Base exception for PAY SOFIA integration errors."""


class PaySofiaConfigError(PaySofiaError):
    """Raised when PAY SOFIA credentials or configuration are missing."""


class PaySofiaNetworkError(PaySofiaError):
    """Raised on network timeouts or connectivity failures with PAY SOFIA."""


class PaySofiaAPIError(PaySofiaError):
    """Raised when PAY SOFIA returns a non-2xx HTTP response."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        response_body: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.response_body = response_body


class PaySofiaVerificationError(PaySofiaError):
    """Raised when PAY SOFIA response fails financial integrity checks."""
