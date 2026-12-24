from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import uuid4

import psycopg
import pytest
from django.db import OperationalError
from hypothesis import given
from hypothesis import strategies as st
from rest_framework.exceptions import ValidationError

from apps.integrity.transactions import (
    CommercialUnavailable,
    classify_database_error,
    execute_command,
    sqlstate,
    strict_validate,
)
from apps.inventory.serializers import ReceiptSerializer
from apps.sales.serializers import DraftCreateSerializer


def test_sqlstate_from_wrapped_database_error():
    error = OperationalError("Database failure")

    error.__cause__ = psycopg.errors.DeadlockDetected("Deadlock")

    assert sqlstate(error) == "40P01"

    assert classify_database_error(error) == "retryable"


@pytest.mark.parametrize(
    ("database_error", "expected"),
    [
        (
            psycopg.errors.SerializationFailure,
            "retryable",
        ),
        (
            psycopg.errors.DeadlockDetected,
            "retryable",
        ),
        (
            psycopg.errors.LockNotAvailable,
            "retryable",
        ),
        (
            psycopg.errors.UniqueViolation,
            "conflict",
        ),
        (
            psycopg.errors.InsufficientPrivilege,
            "forbidden",
        ),
        (
            psycopg.errors.InvalidParameterValue,
            "invalid_input",
        ),
        (
            psycopg.errors.QueryCanceled,
            "timeout",
        ),
    ],
)
def test_database_error_classification(
    database_error,
    expected,
):
    assert classify_database_error(database_error()) == expected


def test_unknown_command_field_rejected():
    with pytest.raises(ValidationError):
        strict_validate(
            ReceiptSerializer,
            {
                "warehouse_id": str(uuid4()),
                "lot_id": str(uuid4()),
                "quantity": "10",
                "unit_cost": "1000",
                "reason": "Test",
                "actor_principal_id": str(uuid4()),
            },
        )


def test_unknown_nested_sale_field_rejected():
    with pytest.raises(ValidationError):
        strict_validate(
            DraftCreateSerializer,
            {
                "warehouse_id": str(uuid4()),
                "lines": [
                    {
                        "lot_id": str(uuid4()),
                        "quantity": "1",
                        "unit_price": "1",
                    }
                ],
            },
        )


@given(st.integers(min_value=1, max_value=100000))
def test_equivalent_quantity_representations(quantity):
    payload = {
        "warehouse_id": str(uuid4()),
        "lot_id": str(uuid4()),
        "unit_cost": "1000",
        "reason": "Test receipt",
    }

    first = strict_validate(
        ReceiptSerializer,
        {
            **payload,
            "quantity": str(quantity),
        },
    )

    second = strict_validate(
        ReceiptSerializer,
        {
            **payload,
            "quantity": f"{quantity}.000000",
        },
    )

    assert first == second


@given(
    st.integers(min_value=1, max_value=100000),
    st.integers(min_value=0, max_value=1000000),
)
def test_receipt_decimal_precision(
    quantity,
    cost_minor_units,
):
    unit_cost = Decimal(cost_minor_units) / Decimal("10000")

    validated = strict_validate(
        ReceiptSerializer,
        {
            "warehouse_id": str(uuid4()),
            "lot_id": str(uuid4()),
            "quantity": str(quantity),
            "unit_cost": str(unit_cost),
            "reason": "Generated receipt",
        },
    )

    assert isinstance(
        validated["quantity"],
        Decimal,
    )

    assert isinstance(
        validated["unit_cost"],
        Decimal,
    )

    assert validated["quantity"] == quantity
    assert validated["unit_cost"] == unit_cost


def test_retry_reuses_original_parameters():
    connection = MagicMock()

    connection.in_atomic_block = False
    connection.get_autocommit.return_value = True

    cursor = connection.cursor.return_value.__enter__.return_value

    calls = []

    command_sql = "SELECT test_command(%s)::TEXT"
    parameters = [str(uuid4())]

    def execute(statement, params=None):

        if statement == command_sql:
            calls.append(list(params))

            if len(calls) == 1:
                error = OperationalError("Temporary database failure")

                error.__cause__ = psycopg.errors.DeadlockDetected()

                raise error

    cursor.execute.side_effect = execute

    cursor.fetchone.return_value = ('{"replayed":false}',)

    with (
        patch(
            "apps.integrity.transactions.connections",
            {"default": connection},
        ),
        patch("apps.integrity.transactions.transaction.atomic") as atomic,
        patch("apps.integrity.transactions.time.sleep"),
    ):
        result = execute_command(
            domain="sales",
            action="complete",
            request_id=uuid4(),
            statement=command_sql,
            parameters=parameters,
        )

        assert atomic.call_count == 2

    assert result == {"replayed": False}

    assert calls == [
        parameters,
        parameters,
    ]


@pytest.mark.parametrize("elapsed", [12, 14.999, 16])
def test_retries_share_execution_deadline(elapsed):
    connection = MagicMock(in_atomic_block=False)
    connection.get_autocommit.return_value = True
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = ('{"replayed":false}',)
    now = [0.0]
    budgets = []
    calls = []

    def execute(statement, params=None):
        if "set_config" in statement:
            budgets.append(params[0])
        if statement == "SELECT fixture()":
            calls.append(statement)
            if len(calls) == 1:
                now[0] = elapsed
                error = OperationalError("Temporary")
                error.__cause__ = psycopg.errors.DeadlockDetected()
                raise error

    cursor.execute.side_effect = execute
    with (
        patch("apps.integrity.transactions.connections", {"default": connection}),
        patch("apps.integrity.transactions.transaction.atomic"),
        patch("apps.integrity.transactions.time.monotonic", side_effect=lambda: now[0]),
        patch("apps.integrity.transactions.random.uniform", return_value=0.05),
        patch(
            "apps.integrity.transactions.time.sleep",
            side_effect=lambda pause: now.__setitem__(0, now[0] + pause),
        ) as sleep,
    ):

        def attempt():
            return execute_command(
                domain="sales",
                action="complete",
                request_id=uuid4(),
                statement="SELECT fixture()",
                parameters=[],
            )

        if elapsed >= 14.999:
            with pytest.raises(CommercialUnavailable):
                attempt()
            sleep.assert_not_called()
            assert len(calls) == 1 and budgets == ["15000ms"]
        else:
            assert attempt() == {"replayed": False}
            assert len(calls) == 2
            assert budgets[0] == "15000ms" and 2949 <= int(budgets[1][:-2]) <= 2950
