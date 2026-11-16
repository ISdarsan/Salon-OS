"""Remove secrets from data before it is logged or stored in the audit log."""

import re
from typing import Any

REDACTED = "[REDACTED]"

_SENSITIVE_KEY = re.compile(
    r"(pass(word|wd)?|secret|token|authorization|api[_-]?key|apikey|private[_-]?key|credential|cookie|jwt)",
    re.IGNORECASE,
)
# Bearer tokens / JWTs / Supabase-style keys that appear inside free-text values.
_SENSITIVE_VALUE = re.compile(
    r"(eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|sb_secret_\S+|Bearer\s+\S+)"
)


def redact(value: Any) -> Any:
    """Return a copy of `value` with sensitive keys and token-like strings replaced."""
    if isinstance(value, dict):
        return {
            key: REDACTED if _SENSITIVE_KEY.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list | tuple):
        return [redact(item) for item in value]
    if isinstance(value, str):
        return _SENSITIVE_VALUE.sub(REDACTED, value)
    return value
