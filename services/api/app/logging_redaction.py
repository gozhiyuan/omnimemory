"""Redact credentials and signatures from log records (SEC-06)."""

from __future__ import annotations

import re

from loguru import logger

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[REDACTED]"),
    (re.compile(r"omni_sk_[A-Za-z0-9_-]+"), "omni_sk_[REDACTED]"),
    (re.compile(r"(?i)(X-Amz-(?:Signature|Credential|Security-Token)=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:^|[?&\s])(?:Signature|code|access_token|refresh_token|id_token|client_secret)=)[^&\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(\"(?:access_token|refresh_token|id_token|client_secret|password|token)\"\s*:\s*\")[^\"]+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(x-device-token\s*[:=]\s*)\S+"), r"\1[REDACTED]"),
    # user:password@ in any URL; the username may be empty (redis://:password@host).
    (re.compile(r"([a-z][a-z0-9+.-]*://[^:/\s@]*:)[^@\s/]+(@)"), r"\1[REDACTED]\2"),
]


def redact(text: str) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _patch(record) -> None:
    record["message"] = redact(record["message"])
    exception = record.get("exception")
    if exception is not None and exception.value is not None:
        try:
            exception.value.args = tuple(redact(str(arg)) for arg in exception.value.args)
        except Exception:  # pragma: no cover - never fail logging
            pass


_installed = False


def install() -> None:
    """Apply redaction to every loguru record in this process."""
    global _installed
    if not _installed:
        logger.configure(patcher=_patch)
        _installed = True
