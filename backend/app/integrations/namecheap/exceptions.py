class NamecheapError(Exception):
    """Base error for the Namecheap integration."""


class NamecheapConfigError(NamecheapError):
    """Raised when Namecheap API credentials are not configured."""


class NamecheapNetworkError(NamecheapError):
    """Raised on timeouts, connection failures or non-200 HTTP responses."""


class NamecheapAPIError(NamecheapError):
    """Raised when Namecheap answers ApiResponse Status="ERROR"."""

    def __init__(self, message: str, *, error_numbers: list[str] | None = None) -> None:
        super().__init__(message)
        self.error_numbers = error_numbers or []

    @property
    def domain_unavailable(self) -> bool:
        # 3019166 / 4019166: "Domain not available" (domains.create)
        return any(num in {"3019166", "4019166"} for num in self.error_numbers)
