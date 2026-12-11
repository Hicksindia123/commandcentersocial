"""Structured logging with automatic credential and token redaction."""

import logging
import re
from typing import Pattern, Tuple

_REDACTION_PATTERNS: Tuple[Tuple[Pattern[str], str], ...] = (
    # Bearer JWT / OAuth tokens
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    # Amazon access token header or JSON fields
    (
        re.compile(
            r'(["\']?(?:x-amz-access-token|access_token|refresh_token|client_secret|client_id|APP_SECRET_KEY|AMAZON_LWA_[A-Z_]+)["\']?\s*[:=]\s*["\']?)([^"\'\s,}]+)',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # Google service account private key PEM block
    (
        re.compile(
            r"-----BEGIN PRIVATE KEY-----.*?-----END PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    # LWA refresh token prefix pattern (Atzr|...)
    (re.compile(r"Atzr\|[A-Za-z0-9\-._~+/=]+"), "Atzr|[REDACTED]"),
)


def redact_sensitive_text(message: str) -> str:
    """Mask known credential, token, and private-key patterns from log strings."""
    sanitized = message
    for pattern, replacement in _REDACTION_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class SecretRedactionFilter(logging.Filter):
    """Logging filter that ensures credentials are never emitted to logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_sensitive_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: redact_sensitive_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                record.args = tuple(
                    redact_sensitive_text(a) if isinstance(a, str) else a
                    for a in record.args
                )
        return True


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure root application logger with SecretRedactionFilter attached."""
    root_logger = logging.getLogger("hicks_command_centre")
    root_logger.setLevel(getattr(logging, level.upper(), logging.INFO))

    if not root_logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%SZ",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SecretRedactionFilter())
        root_logger.addHandler(handler)
    else:
        for handler in root_logger.handlers:
            if not any(isinstance(f, SecretRedactionFilter) for f in handler.filters):
                handler.addFilter(SecretRedactionFilter())

    return root_logger
