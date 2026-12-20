"""Structured logging that never emits secrets."""

from __future__ import annotations

import logging
import re
import sys
from typing import Iterable

_SECRET_PATTERNS = (
    re.compile(r"(?i)(password|passwd|api[_-]?key|authorization|cookie|sid)=([^\s&]+)"),
    re.compile(r"(?i)(Bearer\s+)(\S+)"),
    re.compile(r"(?i)(X-Api-Key:\s*)(\S+)"),
)


class RedactingFilter(logging.Filter):
    """Strip credential-looking values from log records."""

    def __init__(self, secrets: Iterable[str] | None = None) -> None:
        super().__init__()
        self._secrets = [value for value in (secrets or []) if value]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact(message, self._secrets)
        if redacted != message:
            record.msg = redacted
            record.args = ()
        return True


def redact(message: str, secrets: Iterable[str] | None = None) -> str:
    redacted = message
    for secret in secrets or []:
        if secret:
            redacted = redacted.replace(secret, "***")
    for pattern in _SECRET_PATTERNS:
        redacted = pattern.sub(lambda match: f"{match.group(1)}***", redacted)
    return redacted


def setup_logging(level: str = "INFO", secrets: Iterable[str] | None = None) -> logging.Logger:
    logger = logging.getLogger("scryer_sentinel")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    redactor = RedactingFilter(secrets)
    handler.addFilter(redactor)
    logger.addFilter(redactor)
    logger.addHandler(handler)
    logger.propagate = False
    return logger
