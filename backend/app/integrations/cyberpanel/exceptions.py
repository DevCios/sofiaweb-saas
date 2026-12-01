class CyberPanelError(Exception):
    """Base error for CyberPanel integration."""


class CyberPanelConfigError(CyberPanelError):
    """Raised when CyberPanel credentials are not configured."""


class CyberPanelAPIError(CyberPanelError):
    """Raised when CyberPanel rejects an operation."""
