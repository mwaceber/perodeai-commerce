import getpass
import json
from decimal import Decimal
from uuid import uuid4

import inventory_demo as api


def main():
    email = input("Development account email: ")

    password = getpass.getpass("Password: ")

    api.csrf_token = api.request(
        "/auth/csrf/"
    )["csrf_token"]

    login = api.request(
        "/auth/login/",
        {
            "email": email,
            "password": password,
        },
    )

    api.csrf_token = login["csrf_token"]

    del password

    confirmation = input(
        "Create a separate development business "
        "with fictional commercial records? "
        "Type YES: "
    )

    if confirmation != "YES":
        api.request("/auth/logout/", {})
        return


    suffix = uuid4().hex[:8]

    organization = api.request(
        "/organizations/onboard/",
        {
            "slug": f"day009-test-{suffix}",
            "display_name": "DAY009 SALES TEST BUSINESS",
            "business_type": "retail",
            "base_currency": "TZS",
            "timezone": "Africa/Dar_es_Salaam",
            "branch_name": "Development Main Branch",
        },
        idempotent=True,
    )

    org = organization["organization_id"]

    org_base = f"/organizations/{org}/"

    catalog = org_base + "catalog/"
    inventory = org_base + "inventory/"
    sales = org_base + "sales/"

    branch = api.request(
        org_base + "branches/"
    )[0]["id"]


    # Establish a physical catalogue product.

    product = api.request(
        catalog + "products/",
        {
            "name": "DAY009 TEST PERFUME",
            "description": "Development-only merchandise.",
        },
    )["id"]

    variant = api.request(
        catalog + "variants/create/",
        {
            "product_id": product,
            "sku": f"TEST-SALE-{suffix.upper()}",
            "name": "50 ml Test Bottle",
            "unit_code": "EA",
        },
    )["id"]

    api.request(
        catalog + f"variants/{variant}/prices/create/",
        {
            "expected_revision": 0,
            "selling_price": "25000.0000",
            "acquisition_cost": None,
        },
    )

    api.request(
        catalog + f"variants/{variant}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )

    api.request(
        catalog + f"products/{product}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )


    # Establish inventory.

    warehouse = api.request(
        inventory + "warehouses/create/",
        {
            "branch_id": branch,
            "code": "TEST-MAIN",
            "name": "Test Warehouse",
        },
        idempotent=True,
    )["warehouse_id"]

    item = api.request(
        inventory + "items/create/",
        {
            "variant_id": variant,
            "tracking_mode": "none",
        },
        idempotent=True,
    )

    lot = item["default_lot_id"]

    for quantity, cost in [
        ("30", "12000"),
        ("20", "14000"),
    ]:
        api.request(
            inventory + "receipts/",
            {
                "warehouse_id": warehouse,
                "lot_id": lot,
                "quantity": quantity,
                "unit_cost": cost,
                "reason": "Development test receipt",
            },
            idempotent=True,
        )


    # Register a development customer.

    customer = api.request(
        sales + "customers/create/",
        {
            "display_name": "DEVELOPMENT CUSTOMER",
            "external_reference": f"TEST-{suffix}",
        },
        idempotent=True,
    )["customer_id"]


    # Create the sale with a transaction discount.

    draft = api.request(
        sales + "drafts/create/",
        {
            "warehouse_id": warehouse,
            "customer_id": customer,
            "transaction_discount": "5000.00",
            "lines": [
                {
                    "lot_id": lot,
                    "quantity": "3",
                }
            ],
        },
        idempotent=True,
    )

    sale_id = draft["sale_id"]

    api.request(
        sales + "confirm/",
        {"sale_id": sale_id},
        idempotent=True,
    )


    # Complete checkout using mixed payments.

    checkout = api.request(
        sales + "complete/",
        {
            "sale_id": sale_id,
            "payments": [
                {
                    "method": "cash",
                    "amount": "30000.00",
                },
                {
                    "method": "mobile_money",
                    "amount": "30000.00",
                    "external_reference": (
                        f"FAKE-TEST-MM-{suffix}"
                    ),
                },
            ],
        },
        idempotent=True,
    )

    print(
        "Internal receipt:",
        checkout["receipt_number"],
    )

    position = api.request(
        sales + f"transactions/?sale_id={sale_id}"
    )[0]

    assert (
        Decimal(position["net_amount"])
        == Decimal("70000")
    )

    assert (
        Decimal(position["outstanding_amount"])
        == Decimal("10000")
    )

    profit = api.request(
        sales + f"profit/?sale_id={sale_id}"
    )[0]

    assert (
        Decimal(profit["original_cogs"])
        == Decimal("38400")
    )

    assert (
        Decimal(profit["gross_profit"])
        == Decimal("31600")
    )


    # Settle the outstanding payment.

    api.request(
        sales + "payments/record/",
        {
            "sale_id": sale_id,
            "method": "cash",
            "amount": "10000.00",
        },
        idempotent=True,
    )

    lines = api.request(
        sales + f"lines/?sale_id={sale_id}"
    )

    payments = api.request(
        sales + f"payments/?sale_id={sale_id}"
    )

    original_cash_payment = next(
        payment
        for payment in payments
        if payment["entry_type"] == "payment"
        and payment["method"] == "cash"
        and Decimal(payment["amount"]) == 30000
    )


    # Accept one restockable merchandise return.

    api.request(
        sales + "returns/record/",
        {
            "sale_id": sale_id,
            "sale_line_id": lines[0]["id"],
            "quantity": "1",
            "restock": True,
            "reason": "Development return simulation",
        },
        idempotent=True,
    )


    # Record its monetary refund.

    api.request(
        sales + "refunds/record/",
        {
            "sale_id": sale_id,
            "original_payment_id": (
                original_cash_payment["id"]
            ),
            "amount": "23333.33",
            "reason": "Development refund simulation",
        },
        idempotent=True,
    )


    final_profit = api.request(
        sales + f"profit/?sale_id={sale_id}"
    )[0]

    final_stock = api.request(
        inventory
        + f"valuation/?warehouse_id={warehouse}"
    )[0]

    assert (
        Decimal(final_profit["net_revenue"])
        == Decimal("46666.67")
    )

    assert (
        Decimal(final_profit["net_cogs"])
        == Decimal("25600")
    )

    assert (
        Decimal(final_profit["gross_profit"])
        == Decimal("21066.67")
    )

    assert Decimal(final_stock["on_hand"]) == 48

    assert (
        Decimal(final_stock["inventory_value"])
        == Decimal("614400")
    )


    # Reconcile both commercial domains.

    sale_checks = api.request(
        sales + f"reconciliation/?sale_id={sale_id}"
    )

    inventory_checks = api.request(
        inventory
        + f"reconciliation/?warehouse_id={warehouse}"
    )

    assert sale_checks
    assert inventory_checks

    assert all(
        row["is_consistent"]
        for row in sale_checks
    )

    assert all(
        row["is_consistent"]
        for row in inventory_checks
    )


    print("\nFinal commercial position:")
    print(json.dumps(final_profit, indent=2))

    print("\nFinal inventory position:")
    print(json.dumps(final_stock, indent=2))

    print("\nDevelopment organization:", org)
    print("Completed sale:", sale_id)
    print("Sales and inventory reconciliation passed.")

    api.request("/auth/logout/", {})


if __name__ == "__main__":
    main()