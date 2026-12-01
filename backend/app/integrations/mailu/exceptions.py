class MailuError(Exception):
    """Base error for Mailu REST API integration."""


class MailuConfigError(MailuError):
    """Raised when Mailu admin token is not configured."""


class MailuAPIError(MailuError):
    """Raised when Mailu returns an error response."""

    def __init__(self, message: str, *, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code
