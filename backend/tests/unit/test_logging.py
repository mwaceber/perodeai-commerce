import json
import logging
import sys

from apps.core.logging import (
    JsonFormatter,
    request_id_context,
)


def test_structured_log_format():
    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="perodeai.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="test.event",
        args=(),
        exc_info=None,
    )

    token = request_id_context.set("test-correlation-id")

    try:
        result = json.loads(formatter.format(record))

    finally:
        request_id_context.reset(token)

    assert result["level"] == "INFO"

    assert result["event"] == "test.event"

    assert result["request_id"] == "test-correlation-id"


def test_exception_messages_are_not_logged():
    formatter = JsonFormatter()

    try:
        raise RuntimeError("sensitive-exception-content")

    except RuntimeError:
        record = logging.LogRecord(
            name="perodeai.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="test.failure",
            args=(),
            exc_info=sys.exc_info(),
        )

        output = formatter.format(record)

    result = json.loads(output)

    assert result["error_type"] == "RuntimeError"

    assert "stack" in result

    assert "sensitive-exception-content" not in output
