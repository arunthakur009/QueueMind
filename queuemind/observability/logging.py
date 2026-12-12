"""Structured JSON logging with correlation ID propagation and secret redaction."""

import json
import logging
import re
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

from queuemind.audit.ledger import redact_sensitive_data

_correlation_id_var: ContextVar[str | None] = ContextVar("queuemind_correlation_id", default=None)

_SECRET_PATTERN = re.compile(
    r"(Bearer\s+[A-Za-z0-9\-._~+/]+=*|sk-[A-Za-z0-9\-_]{8,}|postgresql\+psycopg://[^\s\"']+|postgres://[^\s\"']+)",
    re.IGNORECASE,
)


def get_correlation_id() -> str | None:
    """Return the active request correlation ID from context."""
    return _correlation_id_var.get()


def set_correlation_id(correlation_id: str | None) -> Token[str | None]:
    """Bind a correlation ID into the current async/thread context."""
    return _correlation_id_var.set(correlation_id)


def reset_correlation_id(token: Token[str | None]) -> None:
    """Restore previous correlation ID context."""
    _correlation_id_var.reset(token)


def sanitize_log_text(text: str) -> str:
    """Redact bearer tokens, API keys, and DSN credentials from log strings."""
    return _SECRET_PATTERN.sub("[REDACTED]", text)


class JsonLogFormatter(logging.Formatter):
    """Formats log records as single-line JSON with sensitive field redaction."""

    _RESERVED_ATTRS = frozenset(
        {
            "args",
            "asctime",
            "created",
            "exc_info",
            "exc_text",
            "filename",
            "funcName",
            "levelname",
            "levelno",
            "lineno",
            "module",
            "msecs",
            "message",
            "msg",
            "name",
            "pathname",
            "process",
            "processName",
            "relativeCreated",
            "stack_info",
            "thread",
            "threadName",
            "taskName",
        }
    )

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_log_text(record.getMessage()),
            "correlation_id": getattr(record, "correlation_id", None) or get_correlation_id(),
        }
        extras: dict[str, Any] = {}
        for key, val in record.__dict__.items():
            if key in self._RESERVED_ATTRS or key.startswith("_"):
                continue
            if key == "correlation_id":
                continue
            extras[key] = val
        if extras:
            redacted = redact_sensitive_data(extras)
            if isinstance(redacted, dict):
                for key, val in redacted.items():
                    payload[key] = (
                        sanitize_log_text(val) if isinstance(val, str) else val
                    )
        if record.exc_info:
            payload["exception"] = sanitize_log_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(level: int = logging.INFO) -> logging.Logger:
    """Configure the root QueueMind logger for structured JSON output."""
    logger = logging.getLogger("queuemind")
    logger.setLevel(level)
    has_json_handler = any(
        isinstance(getattr(h, "formatter", None), JsonLogFormatter) for h in logger.handlers
    )
    if not has_json_handler:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.handlers.clear()
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def get_logger(name: str = "queuemind") -> logging.Logger:
    """Return a structured QueueMind logger."""
    configure_logging()
    return logging.getLogger(name)
