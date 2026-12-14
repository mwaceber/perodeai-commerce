import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import pytest
from django.conf import settings
from django.db import connections

from tests.integration.test_business_management import (
    accept_invitation,
    create_actor,
    create_business,
    invite_existing,
    new_client,
    write,
)
from tests.integration.test_catalog import (
    catalog_url,
    create_price,
)
from tests.integration.test_inventory import (
    assert_reconciled,
    balance,
    create_warehouse,
    receipt,
    setup_inventory,
)
from tests.integration.test_inventory import command as inventory_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_SALES_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def sales_url(org):
    return f"/api/v1/organizations/{org}/sales/"


def command(client, base, route, payload, key=None):
    return write(
        client,
        base + route,
        payload,
        HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
    )


def prepare(quantity=10, cost=12800):
    f = setup_inventory()

    f["sales"] = sales_url(f["org"])

    price = create_price(
        f["owner"],
        catalog_url(f["org"]),
        f["variant"],
        revision=1,
        price="25000.0000",
    )

    assert price.status_code == 201

    assert receipt(f, quantity, cost).status_code == 201

    return f


def create_draft(
    f,
    quantity=1,
    *,
    client=None,
    transaction_discount="0.00",
    line_discount="0.00",
    reservation_id=None,
    customer_id=None,
    key=None,
):
    return command(
        client or f["owner"],
        f["sales"],
        "drafts/create/",
        {
            "warehouse_id": f["warehouse"],
            "customer_id": customer_id,
            "transaction_discount": transaction_discount,
            "lines": [
                {
                    "lot_id": f["lot"],
                    "quantity": str(quantity),
                    "line_discount": line_discount,
                    "reservation_id": reservation_id,
                }
            ],
        },
        key=key,
    )


def confirm(f, sale_id, client=None):
    return command(
        client or f["owner"],
        f["sales"],
        "confirm/",
        {"sale_id": sale_id},
    )


def complete(
    f,
    sale_id,
    payments=None,
    *,
    client=None,
    key=None,
):
    return command(
        client or f["owner"],
        f["sales"],
        "complete/",
        {
            "sale_id": sale_id,
            "payments": payments or [],
        },
        key=key,
    )


def confirmed_sale(f, quantity=1, **kwargs):
    response = create_draft(
        f,
        quantity,
        **kwargs,
    )

    assert response.status_code == 201, response.json()

    sale_id = response.json()["sale_id"]

    assert (
        confirm(
            f,
            sale_id,
            kwargs.get("client"),
        ).status_code
        == 201
    )

    return sale_id


def read(f, resource, sale_id=None, client=None):
    params = {}

    if sale_id is not None:
        params["sale_id"] = sale_id

    response = (client or f["owner"]).get(
        f["sales"] + resource + "/",
        params,
    )

    assert response.status_code == 200, response.json()

    return response.json()


def assert_sales_reconciled(f, sale_id):
    rows = read(f, "reconciliation", sale_id)

    assert len(rows) == 1
    assert rows[0]["is_consistent"]

    assert_reconciled(f)


def test_mixed_payment_checkout_and_actual_profit():
    f = prepare(quantity=50, cost=12800)

    customer = command(
        f["owner"],
        f["sales"],
        "customers/create/",
        {"display_name": "Development Customer"},
    )

    assert customer.status_code == 201

    sale_id = confirmed_sale(
        f,
        3,
        transaction_discount="5000.00",
        customer_id=customer.json()["customer_id"],
    )

    # Change the live catalogue price after confirmation.

    changed = create_price(
        f["owner"],
        catalog_url(f["org"]),
        f["variant"],
        revision=2,
        price="30000.0000",
    )

    assert changed.status_code == 201

    result = complete(
        f,
        sale_id,
        [
            {
                "method": "cash",
                "amount": "30000.00",
            },
            {
                "method": "mobile_money",
                "amount": "30000.00",
                "external_reference": uuid4().hex,
            },
        ],
    )

    assert result.status_code == 201

    assert result.json()["receipt_number"] == "S-000000000001"

    row = read(f, "transactions", sale_id)[0]

    assert Decimal(row["gross_amount"]) == 75000
    assert Decimal(row["net_amount"]) == 70000
    assert Decimal(row["total_paid"]) == 60000

    assert Decimal(row["outstanding_amount"]) == 10000

    assert row["payment_status"] == "partially_paid"

    line = read(f, "lines", sale_id)[0]

    assert Decimal(line["unit_price"]) == 25000

    profit = read(f, "profit", sale_id)[0]

    assert Decimal(profit["original_cogs"]) == 38400
    assert Decimal(profit["gross_profit"]) == 31600

    assert Decimal(balance(f)["on_hand"]) == 47

    # Record the final outstanding payment.

    payment = command(
        f["owner"],
        f["sales"],
        "payments/record/",
        {
            "sale_id": sale_id,
            "method": "cash",
            "amount": "10000.00",
        },
    )

    assert payment.status_code == 201

    row = read(f, "transactions", sale_id)[0]

    assert row["payment_status"] == "paid"
    assert Decimal(row["outstanding_amount"]) == 0

    assert len(read(f, "payments", sale_id)) == 3

    assert_sales_reconciled(f, sale_id)


def test_stale_quotation_requires_new_draft():
    f = prepare()

    draft = create_draft(f)

    assert draft.status_code == 201

    sale_id = draft.json()["sale_id"]

    assert (
        create_price(
            f["owner"],
            catalog_url(f["org"]),
            f["variant"],
            revision=2,
            price="27000.0000",
        ).status_code
        == 201
    )

    assert confirm(f, sale_id).status_code == 409

    cancelled = command(
        f["owner"],
        f["sales"],
        "cancel/",
        {"sale_id": sale_id},
    )

    assert cancelled.status_code == 201

    assert complete(f, sale_id).status_code == 409

    row = read(f, "transactions", sale_id)[0]

    assert row["status"] == "cancelled"

    assert Decimal(balance(f)["on_hand"]) == 10

    assert_sales_reconciled(f, sale_id)


def test_failed_payment_rolls_back_entire_checkout():
    f = prepare()

    sale_id = confirmed_sale(f, 2)

    failed = complete(
        f,
        sale_id,
        [
            {
                "method": "cash",
                "amount": "20000.00",
            },
            {
                "method": "cash",
                "amount": "40000.00",
            },
        ],
    )

    # Sale amount is 50,000.
    # Initial payment collection totals 60,000.

    assert failed.status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 10

    assert read(f, "payments", sale_id) == []

    row = read(f, "transactions", sale_id)[0]

    assert row["status"] == "confirmed"
    assert row["receipt_number"] is None

    # A valid retry completes the transaction.

    completed = complete(
        f,
        sale_id,
        [
            {
                "method": "cash",
                "amount": "50000.00",
            }
        ],
    )

    assert completed.status_code == 201

    assert completed.json()["receipt_number"] == "S-000000000001"

    assert Decimal(balance(f)["on_hand"]) == 8

    assert_sales_reconciled(f, sale_id)


def test_multi_line_stock_failure_is_atomic():
    f = setup_inventory(tracking_mode="batch")

    f["sales"] = sales_url(f["org"])

    lots = []

    for code in ["LOT-A", "LOT-B"]:
        result = inventory_command(
            f["owner"],
            f["base"],
            "lots/create/",
            {
                "item_id": f["item"],
                "lot_code": code,
            },
        )

        assert result.status_code == 201

        lots.append(result.json()["lot_id"])

    # Checkout processes lots in UUID order.
    # Make the later lot the one with insufficient stock.

    lots.sort()

    for lot, quantity in [
        (lots[0], 5),
        (lots[1], 1),
    ]:
        assert (
            receipt(
                {**f, "lot": lot},
                quantity,
                1000,
            ).status_code
            == 201
        )

    draft = command(
        f["owner"],
        f["sales"],
        "drafts/create/",
        {
            "warehouse_id": f["warehouse"],
            "lines": [
                {
                    "lot_id": lots[0],
                    "quantity": "2",
                },
                {
                    "lot_id": lots[1],
                    "quantity": "2",
                },
            ],
        },
    )

    assert draft.status_code == 201

    sale_id = draft.json()["sale_id"]

    assert confirm(f, sale_id).status_code == 201

    assert complete(f, sale_id).status_code == 409

    rows = f["owner"].get(f["base"] + "balances/").json()

    quantities = {row["lot_id"]: Decimal(row["on_hand"]) for row in rows}

    assert quantities[lots[0]] == 5
    assert quantities[lots[1]] == 1

    row = read(f, "transactions", sale_id)[0]

    assert row["status"] == "confirmed"

    assert_sales_reconciled(f, sale_id)


def test_checkout_consumes_matching_reservation():
    f = prepare()

    reservation = inventory_command(
        f["owner"],
        f["base"],
        "reservations/create/",
        {
            "warehouse_id": f["warehouse"],
            "lot_id": f["lot"],
            "quantity": "4",
        },
    )

    assert reservation.status_code == 201

    reservation_id = reservation.json()["reservation_id"]

    sale_id = confirmed_sale(
        f,
        4,
        reservation_id=reservation_id,
    )

    assert complete(f, sale_id).status_code == 201

    current = balance(f)

    assert Decimal(current["on_hand"]) == 6
    assert Decimal(current["reserved"]) == 0

    reservations = f["owner"].get(f["base"] + "reservations/").json()

    record = next(row for row in reservations if row["id"] == reservation_id)

    assert record["status"] == "consumed"

    # The same reservation cannot be reused.

    duplicate = create_draft(
        f,
        4,
        reservation_id=reservation_id,
    )

    assert duplicate.status_code == 400

    assert_sales_reconciled(f, sale_id)


def concurrent_clients(owner):
    session_key = owner.cookies[settings.SESSION_COOKIE_NAME].value

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    return clients


def test_concurrent_sales_prevent_overselling():
    f = prepare(quantity=10)

    sale_a = confirmed_sale(f, 7)
    sale_b = confirmed_sale(f, 7)

    clients = concurrent_clients(f["owner"])

    def attempt(pair):
        client, sale_id = pair

        try:
            result = complete(
                f,
                sale_id,
                client=client,
            )

            return result.status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                attempt,
                zip(clients, [sale_a, sale_b], strict=False),
            )
        )

    assert sorted(results) == [201, 409]

    assert Decimal(balance(f)["on_hand"]) == 3

    rows = read(f, "transactions")

    assert sorted(row["status"] for row in rows) == ["completed", "confirmed"]

    assert_sales_reconciled(f, sale_a)
    assert_sales_reconciled(f, sale_b)


def test_concurrent_checkout_idempotency():
    f = prepare(quantity=10)

    sale_id = confirmed_sale(f, 3)

    clients = concurrent_clients(f["owner"])

    key = str(uuid4())

    payments = [
        {
            "method": "cash",
            "amount": "75000.00",
        }
    ]

    def attempt(client):
        try:
            response = complete(
                f,
                sale_id,
                payments,
                client=client,
                key=key,
            )

            return (
                response.status_code,
                response.json(),
            )

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(status for status, _ in results) == [200, 201]

    assert len({result["receipt_number"] for _, result in results}) == 1

    assert Decimal(balance(f)["on_hand"]) == 7

    assert len(read(f, "payments", sale_id)) == 1

    changed_payload = complete(
        f,
        sale_id,
        payments=[],
        key=key,
    )

    assert changed_payload.status_code == 409

    assert_sales_reconciled(f, sale_id)


def test_partial_and_full_returns_with_refunds():
    f = prepare(quantity=10, cost=12800)

    sale_id = confirmed_sale(
        f,
        3,
        transaction_discount="5000.00",
    )

    assert (
        complete(
            f,
            sale_id,
            [
                {
                    "method": "cash",
                    "amount": "70000.00",
                }
            ],
        ).status_code
        == 201
    )

    line = read(f, "lines", sale_id)[0]
    payment = read(f, "payments", sale_id)[0]

    first_return = command(
        f["owner"],
        f["sales"],
        "returns/record/",
        {
            "sale_id": sale_id,
            "sale_line_id": line["id"],
            "quantity": "1",
            "restock": True,
            "reason": "Restockable customer return",
        },
    )

    assert first_return.status_code == 201

    row = read(f, "transactions", sale_id)[0]

    assert Decimal(row["return_credit"]) == Decimal("23333.33")

    assert Decimal(row["refund_due"]) == Decimal("23333.33")

    assert row["payment_status"] == "refund_due"

    assert Decimal(balance(f)["on_hand"]) == 8

    excessive = command(
        f["owner"],
        f["sales"],
        "refunds/record/",
        {
            "sale_id": sale_id,
            "original_payment_id": payment["id"],
            "amount": "23333.34",
            "reason": "Excess refund test",
        },
    )

    assert excessive.status_code == 409

    refunded = command(
        f["owner"],
        f["sales"],
        "refunds/record/",
        {
            "sale_id": sale_id,
            "original_payment_id": payment["id"],
            "amount": "23333.33",
            "reason": "Customer reimbursement",
        },
    )

    assert refunded.status_code == 201

    profit = read(f, "profit", sale_id)[0]

    assert Decimal(profit["net_cogs"]) == 25600

    assert Decimal(profit["gross_profit"]) == Decimal("21066.67")

    over_return = command(
        f["owner"],
        f["sales"],
        "returns/record/",
        {
            "sale_id": sale_id,
            "sale_line_id": line["id"],
            "quantity": "3",
            "restock": False,
            "reason": "Excess quantity test",
        },
    )

    assert over_return.status_code == 409

    final_return = command(
        f["owner"],
        f["sales"],
        "returns/record/",
        {
            "sale_id": sale_id,
            "sale_line_id": line["id"],
            "quantity": "2",
            "restock": False,
            "reason": "Non-restockable return",
        },
    )

    assert final_return.status_code == 201

    final_refund = command(
        f["owner"],
        f["sales"],
        "refunds/record/",
        {
            "sale_id": sale_id,
            "original_payment_id": payment["id"],
            "amount": "46666.67",
            "reason": "Remaining reimbursement",
        },
    )

    assert final_refund.status_code == 201

    row = read(f, "transactions", sale_id)[0]

    assert row["status"] == "refunded"
    assert row["lifecycle_status"] == "completed"
    assert row["return_status"] == "full"

    assert Decimal(row["net_revenue"]) == 0
    assert Decimal(row["net_received"]) == 0
    assert Decimal(row["refund_due"]) == 0

    profit = read(f, "profit", sale_id)[0]

    assert Decimal(profit["net_cogs"]) == 25600
    assert Decimal(profit["gross_profit"]) == -25600

    # Non-restockable merchandise did not
    # increase physical inventory.

    assert Decimal(balance(f)["on_hand"]) == 8

    assert_sales_reconciled(f, sale_id)


def test_duplicate_external_payment_reference():
    f = prepare()

    sale_a = confirmed_sale(f, 1)
    sale_b = confirmed_sale(f, 1)

    reference = uuid4().hex

    payments = [
        {
            "method": "mobile_money",
            "amount": "25000.00",
            "external_reference": reference,
        }
    ]

    assert complete(f, sale_a, payments).status_code == 201

    assert complete(f, sale_b, payments).status_code == 409

    assert Decimal(balance(f)["on_hand"]) == 9

    row = read(f, "transactions", sale_b)[0]

    assert row["status"] == "confirmed"
    assert read(f, "payments", sale_b) == []

    assert_sales_reconciled(f, sale_a)
    assert_sales_reconciled(f, sale_b)


def test_transaction_discount_allocation_is_exact():
    f = setup_inventory(tracking_mode="batch")

    f["sales"] = sales_url(f["org"])

    lots = []

    for code in ["DISCOUNT-A", "DISCOUNT-B"]:
        created = inventory_command(
            f["owner"],
            f["base"],
            "lots/create/",
            {
                "item_id": f["item"],
                "lot_code": code,
            },
        )

        assert created.status_code == 201

        lot = created.json()["lot_id"]
        lots.append(lot)

        assert (
            receipt(
                {**f, "lot": lot},
                5,
                1000,
            ).status_code
            == 201
        )

    draft = command(
        f["owner"],
        f["sales"],
        "drafts/create/",
        {
            "warehouse_id": f["warehouse"],
            "transaction_discount": "0.01",
            "lines": [
                {
                    "lot_id": lots[0],
                    "quantity": "1",
                    "line_discount": "0.01",
                },
                {
                    "lot_id": lots[1],
                    "quantity": "1",
                },
            ],
        },
    )

    assert draft.status_code == 201

    sale_id = draft.json()["sale_id"]

    rows = read(f, "lines", sale_id)

    assert sum(Decimal(row["allocated_discount"]) for row in rows) == Decimal("0.01")

    row = read(f, "transactions", sale_id)[0]

    assert sum(Decimal(line["net_amount"]) for line in rows) == Decimal(
        row["net_amount"]
    )

    assert confirm(f, sale_id).status_code == 201

    assert complete(f, sale_id).status_code == 201

    assert_sales_reconciled(f, sale_id)


def test_staff_sales_authority_and_branch_isolation():
    f = prepare()

    staff, _, email = create_actor()

    branches_url = f"/api/v1/organizations/{f['org']}/branches/"

    main_branch = f["owner"].get(branches_url).json()[0]["id"]

    other_branch = write(
        f["owner"],
        branches_url,
        {
            "code": "OTHER",
            "name": "Other Branch",
        },
    )

    assert other_branch.status_code == 201

    other_warehouse = create_warehouse(
        f["owner"],
        f["org"],
        branch_id=other_branch.json()["id"],
        code="OTHER",
    )

    _, token = invite_existing(
        f["owner"],
        f["org"],
        email,
        role="staff",
        scope="assigned",
        branch_ids=[main_branch],
    )

    assert accept_invitation(staff, token).status_code == 201

    # Staff cannot independently grant discounts.

    assert (
        create_draft(
            f,
            client=staff,
            transaction_discount="100.00",
        ).status_code
        == 403
    )

    # Staff cannot create sales in another branch.

    forbidden = command(
        staff,
        f["sales"],
        "drafts/create/",
        {
            "warehouse_id": other_warehouse,
            "lines": [
                {
                    "lot_id": f["lot"],
                    "quantity": "1",
                }
            ],
        },
    )

    assert forbidden.status_code == 403

    # A legitimate sale is permitted.

    sale_id = confirmed_sale(
        f,
        client=staff,
    )

    assert (
        complete(
            f,
            sale_id,
            [
                {
                    "method": "cash",
                    "amount": "25000.00",
                }
            ],
            client=staff,
        ).status_code
        == 201
    )

    # Ordinary sales reads do not expose costs.

    rows = read(
        f,
        "transactions",
        sale_id,
        client=staff,
    )

    assert len(rows) == 1
    assert "gross_profit" not in rows[0]
    assert "original_cogs" not in rows[0]

    assert (
        staff.get(
            f["sales"] + "profit/",
            {"sale_id": sale_id},
        ).status_code
        == 403
    )

    line = read(
        f,
        "lines",
        sale_id,
        client=staff,
    )[0]

    payment = read(
        f,
        "payments",
        sale_id,
        client=staff,
    )[0]

    assert (
        command(
            staff,
            f["sales"],
            "returns/record/",
            {
                "sale_id": sale_id,
                "sale_line_id": line["id"],
                "quantity": "1",
                "restock": True,
                "reason": "Unauthorized return",
            },
        ).status_code
        == 403
    )

    assert (
        command(
            staff,
            f["sales"],
            "refunds/record/",
            {
                "sale_id": sale_id,
                "original_payment_id": payment["id"],
                "amount": "100.00",
                "reason": "Unauthorized refund",
            },
        ).status_code
        == 403
    )

    # Independent organization owner cannot
    # access the original organization's sale.

    outsider, _, _ = create_actor()

    other_org = create_business(outsider)

    assert outsider.get(f["sales"] + "transactions/").status_code == 403

    assert (
        outsider.get(
            sales_url(other_org) + "transactions/",
            {"sale_id": sale_id},
        ).status_code
        == 403
    )

    assert_sales_reconciled(f, sale_id)


def test_unpaid_sale_return_reduces_receivable():
    f = prepare()

    sale_id = confirmed_sale(f, 2)

    assert (
        complete(
            f,
            sale_id,
        ).status_code
        == 201
    )

    row = read(f, "transactions", sale_id)[0]

    assert row["payment_status"] == "unpaid"

    assert Decimal(row["outstanding_amount"]) == 50000

    line = read(f, "lines", sale_id)[0]

    returned = command(
        f["owner"],
        f["sales"],
        "returns/record/",
        {
            "sale_id": sale_id,
            "sale_line_id": line["id"],
            "quantity": "1",
            "restock": True,
            "reason": "Return on unpaid sale",
        },
    )

    assert returned.status_code == 201

    row = read(f, "transactions", sale_id)[0]

    assert Decimal(row["outstanding_amount"]) == 25000

    assert Decimal(row["refund_due"]) == 0

    # Authenticated session without a CSRF header.

    denied = f["owner"].post(
        f["sales"] + "payments/record/",
        data={
            "sale_id": sale_id,
            "method": "cash",
            "amount": "25000.00",
        },
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=str(uuid4()),
    )

    assert denied.status_code == 403

    assert_sales_reconciled(f, sale_id)
