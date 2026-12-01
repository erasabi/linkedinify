"""JSONL file + stderr logging."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path


class JsonlFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        extra = getattr(record, "extra_payload", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging(log_path: Path, level: str | None = None) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    resolved = (level or os.environ.get("LINKEDINIFY_LOG_LEVEL") or "INFO").upper()
    root = logging.getLogger()
    root.setLevel(resolved)
    if not any(getattr(h, "_linkedinify", False) for h in root.handlers):
        file_handler = logging.FileHandler(log_path)
        file_handler.setFormatter(JsonlFormatter())
        file_handler._linkedinify = True  # type: ignore[attr-defined]
        stream = logging.StreamHandler()
        stream.setLevel(logging.ERROR)
        stream.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        stream._linkedinify = True  # type: ignore[attr-defined]
        root.addHandler(file_handler)
        root.addHandler(stream)


def log_event(logger: logging.Logger, message: str, **payload: object) -> None:
    logger.info(message, extra={"extra_payload": payload})
