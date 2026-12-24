import json
import logging
import random
import time
from collections.abc import Mapping

from django.db import (
    DatabaseError,
    OperationalError,
    connections,
    transaction,
)
from rest_framework import serializers
from rest_framework.exceptions import APIException

from apps.tenancy.onboarding import (
    translate_database_errors,
)

logger = logging.getLogger("perodeai.commercial")

RETRYABLE_STATES = frozenset(
    {
        "40001",
        "40P01",
        "55P03",
    }
)

MAX_ATTEMPTS = 3
COMMAND_BUDGET_SECONDS = 15


class CommercialUnavailable(APIException):
    status_code = 503
    default_detail = (
        "The commercial operation is temporarily "
        "unavailable. Retry with the original "
        "idempotency key and unchanged payload."
    )
    default_code = "commercial_unavailable"


def sqlstate(error):
    seen = set()

    while error is not None and id(error) not in seen:
        seen.add(id(error))

        state = getattr(error, "sqlstate", None)

        if state:
            return state

        error = error.__cause__ or error.__context__

    return None


def classify_database_error(error):
    state = sqlstate(error)

    if state in RETRYABLE_STATES:
        return "retryable"

    if state == "40003" or (state and state.startswith("08")):
        return "unknown_outcome"

    if state == "57014":
        return "timeout"

    if state is None and isinstance(error, OperationalError):
        return "unknown_outcome"

    if state and state.startswith("23"):
        return "conflict"

    if state and state.startswith("22"):
        return "invalid_input"

    if state == "42501":
        return "forbidden"

    return "permanent"


def log_transaction(
    domain,
    action,
    request_id,
    attempt,
    outcome,
    elapsed,
    state=None,
):
    event = {
        "event": "commercial_transaction",
        "domain": domain,
        "action": action,
        "request_id": str(request_id),
        "attempt": attempt,
        "outcome": outcome,
        "duration_ms": round(elapsed * 1000, 2),
        "sqlstate": state,
    }

    message = json.dumps(
        event,
        separators=(",", ":"),
    )

    if outcome in ("committed", "replayed"):
        logger.info(message)
    else:
        logger.warning(message)


def execute_command(
    *,
    domain,
    action,
    request_id,
    statement,
    parameters,
):
    """
    Execute an internally defined, idempotent command.

    The SQL statement must be a developer-defined
    constant, never customer-supplied SQL.
    """

    connection = connections["default"]

    if connection.in_atomic_block or not connection.get_autocommit():
        raise RuntimeError(
            "Commercial commands require an outermost transaction boundary."
        )

    # One execution budget across attempts. Commit and transport failures
    # still require outcome recovery, never a fresh command key.
    deadline = time.monotonic() + COMMAND_BUDGET_SECONDS
    for attempt in range(1, MAX_ATTEMPTS + 1):
        started = time.monotonic()
        if started >= deadline:
            raise CommercialUnavailable()

        try:
            with transaction.atomic(
                using="default",
                durable=True,
            ):
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SET TRANSACTION
                        ISOLATION LEVEL READ COMMITTED
                        """
                    )

                    cursor.execute("SET LOCAL lock_timeout = '2s'")

                    remaining_ms = int((deadline - time.monotonic()) * 1000)
                    # A zero PostgreSQL timeout means unlimited.
                    if remaining_ms <= 0:
                        raise CommercialUnavailable()
                    cursor.execute(
                        "SELECT pg_catalog.set_config('statement_timeout', %s, true)",
                        [f"{remaining_ms}ms"],
                    )
                    if time.monotonic() >= deadline:
                        raise CommercialUnavailable()

                    cursor.execute(
                        statement,
                        parameters,
                    )

                    row = cursor.fetchone()

                    if row is None:
                        raise RuntimeError("Missing commercial command result")

                    result = json.loads(row[0])

            # The atomic block has successfully committed.

        except DatabaseError as exc:
            outcome = classify_database_error(exc)
            state = sqlstate(exc)

            log_transaction(
                domain,
                action,
                request_id,
                attempt,
                outcome,
                time.monotonic() - started,
                state,
            )

            if outcome == "retryable" and attempt < MAX_ATTEMPTS:
                delay = min(
                    0.5,
                    0.05 * (2 ** (attempt - 1)),
                )

                pause = random.uniform(delay / 2, delay)
                if time.monotonic() + pause >= deadline:
                    raise CommercialUnavailable() from exc
                time.sleep(pause)

                continue

            if outcome in (
                "retryable",
                "unknown_outcome",
                "timeout",
            ):
                if outcome == "unknown_outcome":
                    connection.close()

                raise CommercialUnavailable() from exc

            with translate_database_errors():
                raise

        else:
            log_transaction(
                domain,
                action,
                request_id,
                attempt,
                ("replayed" if result.get("replayed") else "committed"),
                time.monotonic() - started,
            )

            return result

    raise CommercialUnavailable()


def reject_unknown_fields(
    serializer,
    value,
    path="payload",
):
    if isinstance(
        serializer,
        serializers.ListSerializer,
    ):
        if isinstance(value, list):
            for index, item in enumerate(value):
                reject_unknown_fields(
                    serializer.child,
                    item,
                    f"{path}.{index}",
                )

        return

    if isinstance(
        serializer,
        serializers.Serializer,
    ) and isinstance(value, Mapping):
        allowed = {
            name for name, field in serializer.fields.items() if not field.read_only
        }

        unknown = set(value) - allowed

        if unknown:
            raise serializers.ValidationError(
                {path: ["Unknown fields: " + ", ".join(sorted(unknown))]}
            )

        for name, item in value.items():
            reject_unknown_fields(
                serializer.fields[name],
                item,
                f"{path}.{name}",
            )


def strict_validate(serializer_class, data):
    serializer = serializer_class(data=data)

    reject_unknown_fields(serializer, data)

    serializer.is_valid(raise_exception=True)

    return serializer.validated_data
