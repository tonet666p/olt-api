"""Logs en JSON, una línea por evento."""

import json
import logging
from datetime import UTC, datetime

# Campos de contexto que se copian al log cuando se pasan con ``extra={...}``.
CONTEXT_FIELDS = ("job_id", "olt_id")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in CONTEXT_FIELDS:
            if (value := getattr(record, field, None)) is not None:
                entry[field] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("olt_api")
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
