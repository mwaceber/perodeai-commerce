import json
import logging
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

request_id_context: ContextVar[str | None] = ContextVar(
    "request_id",
    default=None,
)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        event = (
            record.getMessage() if record.name.startswith("perodeai.") else record.name
        )

        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created,
                UTC,
            ).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": event,
            "request_id": request_id_context.get(),
        }

        for field in (
            "status_code",
            "duration_ms",
            "error_type",
            "http_method",
            "insufficient_products",
            "inconsistent_funnels",
            "limited_sections",
            "gap_days",
        ):
            if hasattr(record, field):
                payload[field] = getattr(record, field)

        if record.exc_info:
            exception_type, _, exception_traceback = record.exc_info

            if exception_type is not None:
                payload["error_type"] = exception_type.__name__

            if exception_traceback is not None:
                payload["stack"] = [
                    {
                        "file": Path(frame.filename).name,
                        "function": frame.name,
                        "line": frame.lineno,
                    }
                    for frame in traceback.extract_tb(exception_traceback)
                ]

        return json.dumps(
            payload,
            ensure_ascii=False,
        )
