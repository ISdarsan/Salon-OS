"""Structured, redacted application logging.

* JSON lines in staging/production, readable text in local development (LOG_FORMAT=auto|json|text).
* Correlation: every record carries the request id (``request_id``) and, inside an agent run, the run id
  (``agent_run_id``) from context variables. The request id is accepted from the caller only when it is short and
  alphanumeric, so it can never carry line breaks or other content into a log line.
* Redaction and sanitising happen in one filter on the application handler, so no call site has to remember them:
  passwords, tokens, API keys, Authorization headers, connection strings, key-like query parameters, e-mail addresses
  and phone numbers are masked; control characters (log injection) are escaped; long values are truncated.
* Exceptions are logged as type + sanitised message + stack frames (file, line, function). The message is cut at
  SQLAlchemy's ``[SQL: ...]`` / ``[parameters: ...]`` sections, which can hold customer data.
* Request and response bodies, prompts and model responses are never logged by this module; call sites must not pass them.

Library loggers that print full URLs (httpx, httpcore) are kept at WARNING so provider URLs and keys never reach a log.
"""

from __future__ import annotations

import contextlib
import copy
import json
import logging
import re
import sys
import traceback
from collections.abc import Iterator
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from app.core.redaction import REDACTED, redact

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
agent_run_id_var: ContextVar[str | None] = ContextVar("agent_run_id", default=None)

MAX_VALUE_LENGTH = 1000
MAX_STACK_FRAMES = 25
_HANDLER_TAG = "_salonos_handler"

_STANDARD_ATTRS = frozenset(
    vars(logging.LogRecord("x", logging.INFO, "x", 0, "", None, None)).keys()
) | {"message", "asctime", "taskName"}

_SENSITIVE_NAME = r"(?:pass(?:word|wd)?|secret|token|authorization|api[_-]?key|apikey|private[_-]?key|credential|cookie|jwt|x-api-key|key)"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host  (database URLs, redis URLs, ...)
    (re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]*)://[^\s/@:]+:[^\s/@]*@"), r"\1://" + REDACTED + "@"),
    # Authorization / Bearer values
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer " + REDACTED),
    (re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/=]{8,}"), "Basic " + REDACTED),
    # JWTs and provider key shapes
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), REDACTED),
    (re.compile(r"\bsb_secret_\S+"), REDACTED),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), REDACTED),
    (re.compile(r"\bAQ\.[A-Za-z0-9_-]{20,}"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), REDACTED),
    # name=value, name: value, "name": "value" for sensitive names
    (
        re.compile(
            rf"""(?ix)(["']?{_SENSITIVE_NAME}["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\s,;&}}\]]+)"""
        ),
        r"\1" + REDACTED,
    ),
    # personal data that has no business in a log line
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"(?<![\w.-])(?!\d{4}-\d{2}-\d{2})\+?\d[\d\s().-]{8,}\d(?![\w.-])"), "[number]"),
)
_SQL_DETAIL = re.compile(
    r"\s*\[(?:SQL|parameters):.*|\s*\(Background on this error.*|\s*LINE \d+:.*|\s*(?:DETAIL|CONTEXT|HINT):.*",
    re.DOTALL,
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _escape(match: re.Match[str]) -> str:
    char = match.group(0)
    return _ESCAPES.get(char, f"\\x{ord(char):02x}")


def sanitize(value: str, limit: int = MAX_VALUE_LENGTH) -> str:
    """Mask secrets and personal data, escape control characters (no log injection) and truncate."""
    for pattern, replacement in _PATTERNS:
        value = pattern.sub(replacement, value)
    value = _CONTROL.sub(_escape, value)
    return value if len(value) <= limit else value[:limit] + "...[truncated]"


def clean(value: Any) -> Any:
    """Make an arbitrary logged value safe: structured redaction for mappings, text sanitising for strings."""
    if isinstance(value, dict | list | tuple):
        value = redact(value)
        return _walk(value)
    if isinstance(value, str):
        return sanitize(value)
    if value is None or isinstance(value, bool | int | float):
        return value
    return sanitize(str(value))


def _walk(value: Any) -> Any:
    if isinstance(value, dict):
        return {sanitize(str(k), 100): _walk(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_walk(v) for v in value]
    if isinstance(value, str):
        return sanitize(value)
    return value if value is None or isinstance(value, bool | int | float) else sanitize(str(value))


def _short_path(filename: str) -> str:
    """Drop the machine-specific part of a source path (home directories, drive letters, venv locations)."""
    path = filename.replace("\\", "/")
    for marker in ("/site-packages/", "/app/", "/tests/"):
        if marker in path:
            return (marker.strip("/") + "/" if marker == "/tests/" else "") + path.rsplit(
                marker, 1
            )[-1]
    return "/".join(path.split("/")[-2:])


def describe_exception(exc_info: Any) -> dict[str, Any]:
    """Type, sanitised message and stack frames of an exception. Never the raw traceback text."""
    exc_type, exc, tb = exc_info
    message = _SQL_DETAIL.sub("", str(exc)) if exc is not None else ""
    frames = [
        f"{_short_path(frame.filename)}:{frame.lineno} in {frame.name}"
        for frame in traceback.extract_tb(tb)[-MAX_STACK_FRAMES:]
    ]
    return {
        "type": getattr(exc_type, "__name__", "Exception"),
        "message": sanitize(message, 500),
        "stack": frames,
    }


class SanitizingFilter(logging.Filter):
    """Sanitises the message and every extra field of a record before any formatter sees it."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a broken format string must never take the request down
            message = str(record.msg)
        record.msg, record.args = sanitize(message), None
        for key in [k for k in record.__dict__ if k not in _STANDARD_ATTRS]:
            if key in ("request_id", "agent_run_id"):
                continue
            record.__dict__[key] = clean(record.__dict__[key])
        record.__dict__["request_id"] = safe_id(
            request_id_var.get() or getattr(record, "request_id", None)
        )
        record.agent_run_id = safe_id(
            agent_run_id_var.get() or getattr(record, "agent_run_id", None)
        )
        if record.exc_info and record.exc_info[0] is not None:
            record.exc_detail = describe_exception(record.exc_info)
            record.exc_info = None
            record.exc_text = None
        return True


_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def safe_id(value: Any) -> str | None:
    """Correlation ids are alphanumeric (and hyphen) only, at most 64 characters; anything else is dropped."""
    return str(value) if value is not None and _ID.match(str(value)) else None


def _extras(record: logging.LogRecord) -> dict[str, Any]:
    skip = {"request_id", "agent_run_id", "exc_detail"}
    return {k: v for k, v in record.__dict__.items() if k not in _STANDARD_ATTRS and k not in skip}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
        }
        run_id = getattr(record, "agent_run_id", None)
        if run_id:
            payload["agent_run_id"] = run_id
        payload.update(_extras(record))
        detail = getattr(record, "exc_detail", None)
        if detail:
            payload["exception"] = detail
        return json.dumps(payload, default=str, separators=(",", ":"))


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        stamp = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
        ids = ""
        if request_id := record.__dict__.get("request_id"):
            ids += f" req={str(request_id)[:8]}"
        if run_id := record.__dict__.get("agent_run_id"):
            ids += f" run={str(run_id)[:8]}"
        extras = "".join(f" {k}={v}" for k, v in _extras(record).items())
        line = f"{stamp} {record.levelname:<7} {record.name}{ids}: {record.getMessage()}{extras}"
        detail = getattr(record, "exc_detail", None)
        if detail:
            line += f"\n    {detail['type']}: {detail['message']}\n    at " + "\n       ".join(
                detail["stack"][-6:]
            )
        return line


class _CopyingStreamHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """Sanitises a copy of each record, so other handlers on the root logger (e.g. a test's) see the original."""

    def handle(self, record: logging.LogRecord) -> bool:
        return super().handle(copy.copy(record))


def resolve_format(setting: str, environment: str) -> str:
    if setting in ("json", "text"):
        return setting
    return "json" if environment in ("staging", "production") else "text"


def configure_logging(level: str = "INFO", fmt: str = "auto", environment: str = "local") -> None:
    """Install the application handler on the root logger. Idempotent; leaves other handlers (e.g. a test's) alone."""
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, _HANDLER_TAG, False)]:
        root.removeHandler(handler)
    handler = _CopyingStreamHandler(sys.stderr)
    setattr(handler, _HANDLER_TAG, True)
    handler.addFilter(SanitizingFilter())
    handler.setFormatter(
        JsonFormatter() if resolve_format(fmt, environment) == "json" else TextFormatter()
    )
    root.addHandler(handler)
    root.setLevel(level.upper())
    # These print full request URLs (query strings, provider keys). Our own access log replaces uvicorn's.
    for noisy in ("httpx", "httpcore", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@contextlib.contextmanager
def bind_agent_run(run_id: Any) -> Iterator[None]:
    """Attach an agent run id to every log record emitted inside the block."""
    token = agent_run_id_var.set(safe_id(run_id))
    try:
        yield
    finally:
        agent_run_id_var.reset(token)
