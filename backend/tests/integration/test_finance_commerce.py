import os
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.integration import test_procurement as purchases
from tests.integration import test_sales as sales
from tests.integration.test_business_management import write
from tests.integration.test_integrity import assert_integrity, compete
from tests.integration.test_inventory import balance

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_ACCOUNTING_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]


def trial_balance(f):
    response = f["owner"].get(f["finance"] + "trial-balance/")
    assert response.status_code == 200, response.json()
    rows = response.json()
    accounts = {
        row["code"]: (Decimal(row["debit"]), Decimal(row["credit"])) for row in rows
    }
    assert len(accounts) == len(rows)
    assert sum(d for d, _ in accounts.values()) == sum(c for _, c in accounts.values())
    return accounts


def receive_and_pay(f, order):
    payload = purchases.receipt_payload(
        f,
        order,
        10,
        expenses=[
            {
                "expense_type": "freight",
                "amount": "10000.00",
                "charged_by_supplier": False,
                "description": "Independent carrier",
            },
            {
                "expense_type": "handling",
                "amount": "5000.00",
                "charged_by_supplier": True,
                "description": "Supplier handling",
            },
        ],
    )
    key = str(uuid4())
    receipt = purchases.command(f, "receipts/create/", payload, key=key)
    assert receipt.status_code == 201, receipt.json()
    replay = purchases.command(f, "receipts/create/", payload, key=key)
    assert replay.status_code == 200 and replay.json()["replayed"]
    trial = trial_balance(f)
    assert trial["INVENTORY"] == (135000, 0)
    assert trial["GRNI"] == (0, 125000)
    assert trial["FREIGHT"] == (0, 10000)

    invoice = purchases.invoice(f, order, receipt.json()["receipt_id"], "125000.00")
    assert invoice.status_code == 201, invoice.json()
    invoice_id = invoice.json()["invoice_id"]
    payment = purchases.command(
        f,
        "payments/record/",
        {
            "purchase_order_id": order,
            "invoice_id": invoice_id,
            "method": "bank_transfer",
            "external_reference": uuid4().hex,
            "amount": "100000.00",
        },
    )
    assert payment.status_code == 201, payment.json()
    return invoice_id


def sell_and_refund(f):
    # Four units at the fixture price of TZS 25,000.125, two units returned.
    sale = sales.confirmed_sale(f, 4)
    tender = [{"method": "cash", "amount": "50000.25"}]
    key = str(uuid4())
    checkout = sales.complete(f, sale, tender, key=key)
    assert checkout.status_code == 201, checkout.json()
    replay = sales.complete(f, sale, tender, key=key)
    assert replay.status_code == 200 and replay.json()["replayed"]
    trial = trial_balance(f)
    assert trial["AR"] == (Decimal("100000.50"), Decimal("50000.25"))
    assert trial["COGS"] == (54000, 0)
    cash = sales.read(f, "payments", sale)[0]
    line = sales.read(f, "lines", sale)[0]
    for route, data in [
        (
            "payments/record/",
            {
                "method": "mobile_money",
                "external_reference": uuid4().hex,
                "amount": "50000.25",
            },
        ),
        (
            "returns/record/",
            {
                "sale_line_id": line["id"],
                "quantity": "2",
                "restock": True,
                "reason": "Unused merchandise",
            },
        ),
        (
            "refunds/record/",
            {
                "original_payment_id": cash["id"],
                "amount": "50000.25",
                "reason": "Cash reimbursement",
            },
        ),
    ]:
        result = sales.command(f["owner"], f["sales"], route, {"sale_id": sale, **data})
        assert result.status_code == 201, (route, result.json())
    return sale


def test_opt_in_commercial_journals_reconcile_to_stock_sales_and_payables():
    f = purchases.prepare()
    f["finance"] = f"/api/v1/organizations/{f['org']}/accounting/"
    enabled = write(
        f["owner"], f["finance"] + "enable/", {}, HTTP_IDEMPOTENCY_KEY=str(uuid4())
    )
    assert enabled.status_code == 201, enabled.json()
    order = purchases.placed_order(f, 10)
    invoice_id = receive_and_pay(f, order)
    sale = sell_and_refund(f)

    line = purchases.read(f, "receipts/lines", order)[0]
    returned = purchases.command(
        f,
        "returns/create/",
        {
            "purchase_order_id": order,
            "receipt_line_id": line["id"],
            "quantity": "2",
            "reason": "Damaged packaging",
        },
    )
    assert returned.status_code == 201, returned.json()
    assert trial_balance(f)["SUPPLIER_RETURNS"] == (27000, 0)
    credit = purchases.command(
        f,
        "credits/record/",
        {
            "purchase_order_id": order,
            "invoice_id": invoice_id,
            "purchase_return_id": returned.json()["return_id"],
            "credit_reference": uuid4().hex,
            "amount": "24000.00",
        },
    )
    assert credit.status_code == 201, credit.json()

    trial = trial_balance(f)
    stock = balance(f, private=True)
    supplier = purchases.read(f, "invoices", order)[0]
    profit = sales.read(f, "profit", sale)[0]
    net = Decimal("50000.25")
    assert trial["INVENTORY"] == (162000, 81000)
    assert Decimal(stock["on_hand"]) == 6
    assert Decimal(stock["inventory_value"]) == 81000
    assert trial["GRNI"] == (125000, 125000)
    assert trial["BANK"] == (0, 100000)
    assert trial["SUPPLIER_RETURNS"] == (27000, 24000)
    assert trial["AP"] == (124000, 125000)
    assert Decimal(supplier["outstanding_amount"]) == 1000
    assert trial["CASH"] == (net, net)
    assert trial["MOBILE"] == (net, 0)
    assert trial["AR"] == (3 * net, 3 * net)
    assert trial["SALES"] == (net, 2 * net)
    assert trial["COGS"] == (54000, 27000)
    assert Decimal(profit["net_revenue"]) == net
    assert Decimal(profit["net_cogs"]) == 27000
    sales.assert_sales_reconciled(f, sale)
    assert_integrity(f)


def test_cutover_stock_adjustment_reversal_and_no_backfill():
    from tests.integration import test_inventory as stock
    from tests.integration.test_integrity import database_connection

    f = sales.prepare(quantity=5, cost=100)
    f["finance"] = f"/api/v1/organizations/{f['org']}/accounting/"
    assert stock.command(f["owner"], f["finance"], "enable/", {}).status_code == 201
    assert trial_balance(f)["INVENTORY"] == (0, 0)
    receipt = stock.receipt(f, 2, 125)
    assert receipt.status_code == 201
    assert trial_balance(f)["INVENTORY"] == (250, 0)
    result = stock.command(
        f["owner"],
        f["base"],
        "reversals/create/",
        {
            "original_operation_id": receipt.json()["operation_id"],
            "reason": "Correction",
        },
    )
    assert result.status_code == 201
    assert trial_balance(f)["INVENTORY"] == (250, 250)
    with database_connection("perodeai_admin") as admin:
        assert admin.execute(
            "SELECT count(*) FROM commerce_finance.reconciliation WHERE organization_id = %s",
            [f["org"]],
        ).fetchone() == (0,)


@pytest.mark.parametrize("replay", [False, True], ids=["distinct-keys", "same-key"])
def test_concurrent_final_collection_posts_once(replay):
    f = sales.prepare(quantity=2)
    f["finance"] = f"/api/v1/organizations/{f['org']}/accounting/"
    assert sales.command(f["owner"], f["finance"], "enable/", {}).status_code == 201
    buyer = sales.command(
        f["owner"], f["sales"], "customers/create/", {"display_name": "Fixture buyer"}
    )
    assert buyer.status_code == 201
    sale = sales.confirmed_sale(f, customer_id=buyer.json()["customer_id"])
    deposit = [{"method": "cash", "amount": "10000.00"}]
    assert sales.complete(f, sale, deposit).status_code == 201
    assert trial_balance(f)["AR"] == (25000, 10000)

    payload = {"sale_id": sale, "method": "cash", "amount": "15000.00"}
    first = str(uuid4())
    second = first if replay else str(uuid4())

    def collect(client, key):
        return sales.command(client, f["sales"], "payments/record/", payload, key=key)

    results = compete(
        f["owner"], [lambda c: collect(c, first), lambda c: collect(c, second)]
    )
    assert sorted(results) == ([200, 201] if replay else [201, 409])
    winner = (first, second)[results.index(201)]
    assert collect(f["owner"], winner).status_code == 200

    position = sales.read(f, "transactions", sale)[0]
    assert position["payment_status"] == "paid"
    assert Decimal(position["outstanding_amount"]) == 0
    assert Decimal(position["total_paid"]) == 25000
    assert len(sales.read(f, "payments", sale)) == 2
    assert Decimal(balance(f)["on_hand"]) == 1
    accounts = trial_balance(f)
    assert accounts["AR"] == (25000, 25000)
    assert accounts["CASH"] == (25000, 0)
    assert accounts["SALES"] == (0, 25000)
    sales.assert_sales_reconciled(f, sale)
    assert_integrity(f)
