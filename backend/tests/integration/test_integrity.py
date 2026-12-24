import os
import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from django.conf import settings
from django.db import connections
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from psycopg import sql

from tests.integration.test_inventory import (
    balance,
    create_warehouse,
    receipt,
)
from tests.integration.test_inventory import command as inventory_command
from tests.integration.test_sales import command as sales_command
from tests.integration.test_sales import (
    complete,
    concurrent_clients,
    confirmed_sale,
    create_draft,
    prepare,
    read,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_INTEGRITY_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def database_connection(role):
    database = settings.DATABASES["default"]

    passwords = {
        "perodeai_admin": "CI_ADMIN_PASSWORD",
        "perodeai_worker": "CI_WORKER_PASSWORD",
    }

    return psycopg.connect(
        dbname=database["NAME"],
        host=database["HOST"],
        port=database["PORT"],
        user=role,
        password=os.environ[passwords[role]],
        autocommit=True,
        connect_timeout=5,
    )


def assert_integrity(f):
    with database_connection("perodeai_admin") as connection:
        rows = connection.execute(
            """
            SELECT issue_code, entity_reference

            FROM operations.all_integrity_findings

            WHERE organization_id = %s::UUID
            """,
            [f["org"]],
        ).fetchall()

    assert rows == []


def test_exclusive_reservation_binding():
    f = prepare(quantity=10)

    reserved = inventory_command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "4",
        },
    )

    assert reserved.status_code == 201

    reservation = reserved.json()["reservation_id"]

    first = create_draft(f, 4, reservation_id=reservation)

    assert first.status_code == 201

    second = create_draft(f, 4, reservation_id=reservation)

    assert second.status_code == 409

    release = inventory_command(
        f["owner"],
        f["base"],
        "reservations/release/",
        {"reservation_id": reservation},
    )

    assert release.status_code == 409

    consume = inventory_command(
        f["owner"],
        f["base"],
        "reservations/consume/",
        {"reservation_id": reservation},
    )

    assert consume.status_code == 409

    assert Decimal(balance(f)["reserved"]) == 4
    assert Decimal(balance(f)["on_hand"]) == 10

    cancelled = sales_command(
        f["owner"],
        f["sales"],
        "cancel/",
        {"sale_id": first.json()["sale_id"]},
    )

    assert cancelled.status_code == 201

    replacement = confirmed_sale(f, 4, reservation_id=reservation)

    assert complete(f, replacement).status_code == 201

    assert Decimal(balance(f)["reserved"]) == 0
    assert Decimal(balance(f)["on_hand"]) == 6

    assert_integrity(f)


def test_exact_inventory_reversal():
    f = prepare(quantity=10, cost=1000)

    received = receipt(f, 5, 1200)

    assert received.status_code == 201

    original = received.json()["operation_id"]

    key = str(uuid4())

    payload = {
        "original_operation_id": original,
        "reason": "Incorrect development receipt",
    }

    result = inventory_command(
        f["owner"],
        f["base"],
        "reversals/create/",
        payload,
        key=key,
    )

    assert result.status_code == 201

    current = balance(f, private=True)

    assert Decimal(current["on_hand"]) == 10

    assert Decimal(current["inventory_value"]) == 10000

    replay = inventory_command(
        f["owner"],
        f["base"],
        "reversals/create/",
        payload,
        key=key,
    )

    assert replay.status_code == 200

    assert replay.json()["operation_id"] == result.json()["operation_id"]

    duplicate = inventory_command(
        f["owner"],
        f["base"],
        "reversals/create/",
        payload,
    )

    assert duplicate.status_code == 409

    assert_integrity(f)


def test_old_inventory_operation_cannot_reverse():
    f = prepare()

    first = receipt(f, 5, 1000)

    assert first.status_code == 201

    assert receipt(f, 2, 1500).status_code == 201

    denied = inventory_command(
        f["owner"],
        f["base"],
        "reversals/create/",
        {
            "original_operation_id": (first.json()["operation_id"]),
            "reason": "Historical receipt reversal test",
        },
    )

    assert denied.status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 17

    assert_integrity(f)


def compete(owner, operations):
    clients = concurrent_clients(owner)

    barrier = Barrier(2, timeout=10)

    def attempt(pair):
        client, operation = pair

        try:
            barrier.wait()

            response = operation(client)

            return response.status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        return list(
            executor.map(
                attempt,
                zip(clients, operations, strict=False),
            )
        )


def test_transfer_competes_with_adjustment():
    f = prepare(quantity=10, cost=1000)

    destination = create_warehouse(
        f["owner"],
        f["org"],
        code="CONCURRENT",
    )

    common = {
        "warehouse_id": f["warehouse"],
        "lot_id": f["lot"],
        "quantity": "7",
        "reason": "Concurrent stock operation",
    }

    results = compete(
        f["owner"],
        [
            lambda client: inventory_command(
                client,
                f["base"],
                "transfers/",
                {
                    **common,
                    "destination_warehouse_id": destination,
                },
            ),
            lambda client: inventory_command(
                client,
                f["base"],
                "adjustments/",
                {
                    **common,
                    "direction": "decrease",
                },
            ),
        ],
    )

    assert sorted(results) == [201, 409]

    assert Decimal(balance(f)["on_hand"]) == 3

    destination_rows = (
        f["owner"]
        .get(
            f["base"] + "balances/",
            {"warehouse_id": destination},
        )
        .json()
    )

    if results[0] == 201:
        assert len(destination_rows) == 1
        assert Decimal(destination_rows[0]["on_hand"]) == 7
    else:
        assert destination_rows == []

    assert_integrity(f)


def test_concurrent_refunds_cannot_over_refund():
    f = prepare()

    sale = confirmed_sale(f, 1)

    assert (
        complete(
            f,
            sale,
            [
                {
                    "method": "cash",
                    "amount": "25000.00",
                }
            ],
        ).status_code
        == 201
    )

    line = read(f, "lines", sale)[0]
    payment = read(f, "payments", sale)[0]

    assert (
        sales_command(
            f["owner"],
            f["sales"],
            "returns/record/",
            {
                "sale_id": sale,
                "sale_line_id": line["id"],
                "quantity": "1",
                "restock": True,
                "reason": "Concurrent refund test",
            },
        ).status_code
        == 201
    )

    payload = {
        "sale_id": sale,
        "original_payment_id": payment["id"],
        "amount": "15000.00",
        "reason": "Concurrent reimbursement",
    }

    def refund(client):
        return sales_command(
            client,
            f["sales"],
            "refunds/record/",
            payload,
        )

    results = compete(
        f["owner"],
        [refund, refund],
    )

    assert sorted(results) == [201, 409]

    position = read(f, "transactions", sale)[0]

    assert Decimal(position["total_refunded"]) == 15000

    assert Decimal(position["refund_due"]) == 10000

    assert_integrity(f)


@hypothesis_settings(
    max_examples=5,
    deadline=None,
)
@given(
    sold=st.integers(min_value=1, max_value=20),
    remaining=st.integers(min_value=0, max_value=20),
    cost=st.integers(min_value=0, max_value=20000),
)
def test_generated_checkout_conservation(
    sold,
    remaining,
    cost,
):
    f = prepare(
        quantity=sold + remaining,
        cost=cost,
    )

    sale = confirmed_sale(f, sold)

    assert complete(f, sale).status_code == 201

    stock = balance(f, private=True)

    assert Decimal(stock["on_hand"]) == remaining

    assert Decimal(stock["inventory_value"]) == remaining * cost

    profit = read(f, "profit", sale)[0]

    assert Decimal(profit["original_cogs"]) == sold * cost

    assert Decimal(profit["gross_profit"]) == sold * (25000 - cost)

    assert_integrity(f)


def test_checkout_rolls_back_when_outbox_fails():
    f = prepare(quantity=10)
    finance = f"/api/v1/organizations/{f['org']}/accounting/"
    assert inventory_command(f["owner"], finance, "enable/", {}).status_code == 201

    sale = confirmed_sale(f, 2)

    with database_connection("perodeai_admin") as admin:
        admin.execute(
            """
            CREATE FUNCTION operations.ci_fail_checkout()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $function$
            BEGIN
                IF NEW.organization_id::TEXT = TG_ARGV[0]
                   AND NEW.source_domain = 'sales'
                   AND NEW.event_type = 'complete'
                THEN
                    RAISE EXCEPTION
                        'Injected CI checkout failure'
                        USING ERRCODE = '23505';
                END IF;

                RETURN NEW;
            END;
            $function$;
            """
        )

        try:
            admin.execute(
                sql.SQL(
                    """
                    CREATE TRIGGER ci_fail_checkout

                    BEFORE INSERT
                    ON operations.commercial_outbox

                    FOR EACH ROW

                    EXECUTE FUNCTION
                        operations.ci_fail_checkout({})
                    """
                ).format(sql.Literal(f["org"]))
            )

            failed = complete(
                f,
                sale,
                [
                    {
                        "method": "cash",
                        "amount": "50000.00",
                    }
                ],
            )

            assert failed.status_code == 409
            assert f["owner"].get(finance + "journals/").json() == []

            assert Decimal(balance(f)["on_hand"]) == 10

            assert read(f, "payments", sale) == []

            position = read(f, "transactions", sale)[0]

            assert position["status"] == "confirmed"

            assert position["receipt_number"] is None

            orphan_events = admin.execute(
                """
                SELECT COUNT(*)

                FROM operations.commercial_outbox

                WHERE organization_id = %s::UUID
                  AND source_domain = 'inventory'
                  AND event_type IN (
                      'sale.issue',
                      'sale.consume'
                  )
                """,
                [f["org"]],
            ).fetchone()[0]

            assert orphan_events == 0

        finally:
            admin.execute(
                """
                DROP TRIGGER IF EXISTS ci_fail_checkout
                ON operations.commercial_outbox
                """
            )

            admin.execute(
                """
                DROP FUNCTION
                operations.ci_fail_checkout()
                """
            )

    assert (
        complete(
            f,
            sale,
            [
                {
                    "method": "cash",
                    "amount": "50000.00",
                }
            ],
        ).status_code
        == 201
    )

    assert Decimal(balance(f)["on_hand"]) == 8

    assert len(f["owner"].get(finance + "journals/").json()) == 2
    assert_integrity(f)


@pytest.mark.parametrize(
    "overlap", [False, True], ids=["sequential", "checkout-waiting"]
)
def test_worker_expires_bound_reservation(overlap):
    f = prepare(quantity=10)

    reserved = inventory_command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "6",
        },
    )

    assert reserved.status_code == 201

    reservation = reserved.json()["reservation_id"]

    sale = confirmed_sale(f, 6, reservation_id=reservation)

    with (
        database_connection("perodeai_admin") as admin,
        database_connection("perodeai_worker") as worker,
    ):
        admin.execute(
            """
            UPDATE commerce_inventory.reservations

            SET
                created_at =
                    NOW() - INTERVAL '30 minutes',

                expires_at =
                    NOW() - INTERVAL '15 minutes'

            WHERE organization_id = %s::UUID
              AND id = %s::UUID
            """,
            [f["org"], reservation],
        )

        client = concurrent_clients(f["owner"])[0]

        def pay():
            try:
                return complete(
                    f, sale, [{"method": "cash", "amount": "150000.00"}], client=client
                ).status_code
            finally:
                connections.close_all()

        # Drain other due fixtures as well. Keep the worker transaction open
        # until PostgreSQL confirms that checkout is waiting on this worker.
        with ThreadPoolExecutor(max_workers=1) as pool:
            with worker.transaction():
                for _ in range(200):
                    outcome = worker.execute(
                        "SELECT operations.expire_reservation_one()"
                    ).fetchone()[0]
                    if outcome == "idle":
                        break
                    assert outcome == "expired"
                else:
                    pytest.fail("Expiry queue did not drain")

                if overlap:
                    checkout = pool.submit(pay)
                    deadline = time.monotonic() + 5
                    while not admin.execute(
                        """
                        SELECT EXISTS (
                            SELECT FROM pg_stat_activity
                            WHERE datname = current_database()
                              AND usename = 'perodeai_app'
                              AND %s = ANY(pg_blocking_pids(pid))
                        )
                        """,
                        [worker.info.backend_pid],
                    ).fetchone()[0]:
                        if checkout.done() or time.monotonic() >= deadline:
                            pytest.fail(
                                "Checkout did not wait for the expiry transaction"
                            )
                        time.sleep(0.01)

            if overlap:
                assert checkout.result(timeout=10) == 409

        assert (
            admin.execute(
                """
                SELECT status FROM commerce_inventory.reservations
                WHERE organization_id = %s::UUID AND id = %s::UUID
                """,
                [f["org"], reservation],
            ).fetchone()[0]
            == "expired"
        )

        binding = admin.execute(
            """
            SELECT status

            FROM commerce_sales.reservation_bindings

            WHERE organization_id = %s::UUID
              AND sale_id = %s::UUID
            """,
            [f["org"], sale],
        ).fetchone()[0]

        assert binding == "expired"

    current = balance(f)

    assert Decimal(current["on_hand"]) == 10
    assert Decimal(current["reserved"]) == 0
    assert Decimal(current["available"]) == 10

    assert complete(f, sale).status_code == 409
    assert read(f, "payments", sale) == []
    assert read(f, "transactions")[0]["status"] == "confirmed"
    assert_integrity(f)


def test_outbox_dead_letter_and_recovery():
    f = prepare()

    sale = confirmed_sale(f, 1)

    completed = complete(f, sale)

    assert completed.status_code == 201

    source_id = completed.json()["command_id"]

    with (
        database_connection("perodeai_admin") as admin,
        database_connection("perodeai_worker") as worker,
    ):
        event = admin.execute(
            """
            SELECT id

            FROM operations.commercial_outbox

            WHERE organization_id = %s::UUID
              AND source_domain = 'sales'
              AND source_id = %s
            """,
            [f["org"], source_id],
        ).fetchone()[0]

        admin.execute(
            """
            CREATE FUNCTION operations.ci_fail_delivery()
            RETURNS TRIGGER
            LANGUAGE plpgsql
            AS $function$
            BEGIN
                IF NEW.id::TEXT = TG_ARGV[0]
                   AND NEW.status = 'processed'
                THEN
                    RAISE EXCEPTION
                        'Injected consumer failure';
                END IF;

                RETURN NEW;
            END;
            $function$;
            """
        )

        try:
            admin.execute(
                sql.SQL(
                    """
                    CREATE TRIGGER ci_fail_delivery

                    BEFORE UPDATE
                    ON operations.commercial_outbox

                    FOR EACH ROW

                    EXECUTE FUNCTION
                        operations.ci_fail_delivery({})
                    """
                ).format(sql.Literal(str(event)))
            )

            for attempt in range(1, 6):
                # Bring only the targeted fixture event
                # to the head of the ready queue.

                admin.execute(
                    """
                    UPDATE operations.commercial_outbox

                    SET available_at =
                        '-infinity'::TIMESTAMPTZ

                    WHERE id = %s
                    """,
                    [event],
                )

                outcome = worker.execute(
                    """
                    SELECT operations.process_outbox_one()
                    """
                ).fetchone()[0]

                expected = "dead" if attempt == 5 else "retry_scheduled"

                assert outcome == expected

                state = admin.execute(
                    """
                    SELECT status, attempts

                    FROM operations.commercial_outbox

                    WHERE id = %s
                    """,
                    [event],
                ).fetchone()

                assert state == (
                    "dead" if attempt == 5 else "pending",
                    attempt,
                )

                receipt_count = admin.execute(
                    """
                    SELECT COUNT(*)

                    FROM operations.commercial_event_receipts

                    WHERE event_id = %s
                    """,
                    [event],
                ).fetchone()[0]

                assert receipt_count == 0

        finally:
            admin.execute(
                """
                DROP TRIGGER IF EXISTS ci_fail_delivery
                ON operations.commercial_outbox
                """
            )

            admin.execute(
                """
                DROP FUNCTION
                operations.ci_fail_delivery()
                """
            )

        # Authorized recovery after the failure is fixed.

        admin.execute(
            """
            SELECT operations.requeue_dead_event(
                %s,
                'CI consumer failure resolved'
            )
            """,
            [event],
        )

        admin.execute(
            """
            UPDATE operations.commercial_outbox
            SET available_at = '-infinity'::TIMESTAMPTZ
            WHERE id = %s
            """,
            [event],
        )

        assert (
            worker.execute("SELECT operations.process_outbox_one()").fetchone()[0]
            == "processed"
        )

        assert (
            admin.execute(
                """
            SELECT COUNT(*)
            FROM operations.commercial_event_receipts
            WHERE event_id = %s
            """,
                [event],
            ).fetchone()[0]
            == 1
        )

        assert (
            admin.execute(
                """
            SELECT COUNT(*)
            FROM operations.outbox_requeues
            WHERE event_id = %s
            """,
                [event],
            ).fetchone()[0]
            == 1
        )

        assert (
            admin.execute(
                """
            SELECT event_count

            FROM operations.commercial_event_counts

            WHERE organization_id = %s::UUID
              AND source_domain = 'sales'
              AND event_type = 'complete'
            """,
                [f["org"]],
            ).fetchone()[0]
            == 1
        )

    assert_integrity(f)


def test_uncommitted_worker_processing_rolls_back():
    f = prepare()

    sale = confirmed_sale(f, 1)

    completed = complete(f, sale)

    assert completed.status_code == 201

    with database_connection("perodeai_admin") as admin:
        event = admin.execute(
            """
            UPDATE operations.commercial_outbox

            SET available_at = '-infinity'::TIMESTAMPTZ

            WHERE organization_id = %s::UUID
              AND source_domain = 'sales'
              AND source_id = %s

            RETURNING id
            """,
            [
                f["org"],
                completed.json()["command_id"],
            ],
        ).fetchone()[0]

        worker = database_connection("perodeai_worker")

        try:
            worker.autocommit = False

            assert (
                worker.execute("SELECT operations.process_outbox_one()").fetchone()[0]
                == "processed"
            )

            # Simulate connection loss before commit.

        finally:
            worker.close()

        state = admin.execute(
            """
            SELECT status
            FROM operations.commercial_outbox
            WHERE id = %s
            """,
            [event],
        ).fetchone()[0]

        assert state == "pending"

        assert (
            admin.execute(
                """
            SELECT COUNT(*)
            FROM operations.commercial_event_receipts
            WHERE event_id = %s
            """,
                [event],
            ).fetchone()[0]
            == 0
        )

    with database_connection("perodeai_worker") as replacement:
        assert (
            replacement.execute("SELECT operations.process_outbox_one()").fetchone()[0]
            == "processed"
        )

    assert_integrity(f)
