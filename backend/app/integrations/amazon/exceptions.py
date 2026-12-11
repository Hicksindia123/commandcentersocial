"""Amazon SP-API and LWA authentication domain exceptions."""


class AmazonSPAPIError(Exception):
    """Base exception for Amazon SP-API integration errors."""


class AmazonConfigError(AmazonSPAPIError):
    """Raised when required Amazon LWA or marketplace settings are missing."""


class AmazonAuthError(AmazonSPAPIError):
    """Raised when LWA token exchange or SP-API authentication fails."""


class AmazonPermissionError(AmazonSPAPIError):
    """Raised when SP-API returns HTTP 403 due to missing app role/permission."""


class AmazonRateLimitError(AmazonSPAPIError):
    """Raised when SP-API rate limit (429) persists across all retries."""
