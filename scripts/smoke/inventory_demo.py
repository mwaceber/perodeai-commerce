import getpass
import http.cookiejar
import json
import urllib.error
import urllib.request
from decimal import Decimal
from uuid import uuid4

BASE = "http://127.0.0.1:8000/api/v1"

client = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(
        http.cookiejar.CookieJar()
    )
)

csrf_token = None


def request(
    path,
    data=None,
    method=None,
    idempotent=False,
):
    headers = {}
    body = None

    if data is not None:
        body = json.dumps(data).encode("utf-8")

        headers["Content-Type"] = "application/json"

        if csrf_token:
            headers["X-CSRFToken"] = csrf_token

    if idempotent:
        key = str(uuid4())

        headers["Idempotency-Key"] = key

        print("Operation key:", key)

    req = urllib.request.Request(
        BASE + path,
        data=body,
        headers=headers,
        method=method,
    )

    try:
        with client.open(req) as response:
            content = response.read()

            return (
                json.loads(content)
                if content
                else None
            )

    except urllib.error.URLError as exc:
        raise SystemExit(
            "Unable to connect to "
            f"{BASE}. Start the backend with "
            "'uv run --locked --env-file .env.runtime "
            "python manage.py runserver 127.0.0.1:8000' "
            "from the backend directory."
        ) from exc

    except urllib.error.HTTPError as exc:
        print("HTTP failure:", exc.code)
        print(exc.read().decode("utf-8"))
        raise SystemExit(1) from exc


def main():
    global csrf_token

    email = input("Development account email: ")

    password = getpass.getpass("Password: ")

    csrf_token = request(
        "/auth/csrf/"
    )["csrf_token"]

    login = request(
        "/auth/login/",
        {
            "email": email,
            "password": password,
        },
    )

    csrf_token = login["csrf_token"]

    del password

    for org in request("/organizations/"):
        print(
            org["organization_id"],
            org["display_name"],
            org["role_code"],
        )

    org = input(
        "Development organization UUID: "
    ).strip()

    confirmation = input(
        "Create and retain development inventory? "
        "Type YES: "
    )

    if confirmation != "YES":
        request("/auth/logout/", {})
        return

    org_base = f"/organizations/{org}/"

    catalog = org_base + "catalog/"
    inventory = org_base + "inventory/"

    branches = request(
        org_base + "branches/"
    )

    active = [
        row for row in branches
        if row["status"] == "active"
    ]

    if not active:
        raise SystemExit(
            "An active branch is required."
        )

    branch = active[0]["id"]

    suffix = uuid4().hex[:8].upper()

    product = request(
        catalog + "products/",
        {
            "name": "DAY008 INVENTORY TEST",
            "description": "Development-only product.",
        },
    )["id"]

    variant = request(
        catalog + "variants/create/",
        {
            "product_id": product,
            "sku": f"TEST-INV-{suffix}",
            "name": "Test Bottle",
            "unit_code": "EA",
        },
    )["id"]

    request(
        catalog + f"variants/{variant}/prices/create/",
        {
            "expected_revision": 0,
            "selling_price": "25000",
            "acquisition_cost": None,
        },
    )

    request(
        catalog + f"variants/{variant}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )

    request(
        catalog + f"products/{product}/status/",
        {
            "status": "active",
            "expected_version": 1,
        },
        method="PUT",
    )

    source = request(
        inventory + "warehouses/create/",
        {
            "branch_id": branch,
            "code": f"TEST-A-{suffix}",
            "name": "Development Warehouse A",
        },
        idempotent=True,
    )["warehouse_id"]

    destination = request(
        inventory + "warehouses/create/",
        {
            "branch_id": branch,
            "code": f"TEST-B-{suffix}",
            "name": "Development Warehouse B",
        },
        idempotent=True,
    )["warehouse_id"]

    item = request(
        inventory + "items/create/",
        {
            "variant_id": variant,
            "tracking_mode": "none",
        },
        idempotent=True,
    )

    lot = item["default_lot_id"]

    common = {
        "warehouse_id": source,
        "lot_id": lot,
    }

    for quantity, cost in [
        ("30", "12000"),
        ("20", "14000"),
    ]:
        request(
            inventory + "receipts/",
            {
                **common,
                "quantity": quantity,
                "unit_cost": cost,
                "reason": "Development stock receipt",
            },
            idempotent=True,
        )

    reservation = request(
        inventory + "reservations/create/",
        {
            **common,
            "quantity": "12",
            "expires_in_minutes": 15,
        },
        idempotent=True,
    )["reservation_id"]

    request(
        inventory + "reservations/consume/",
        {
            "reservation_id": reservation,
        },
        idempotent=True,
    )

    request(
        inventory + "transfers/",
        {
            **common,
            "destination_warehouse_id": destination,
            "quantity": "10",
            "reason": "Development stock transfer",
        },
        idempotent=True,
    )

    request(
        inventory + "adjustments/",
        {
            **common,
            "quantity": "2",
            "direction": "decrease",
            "reason": "Development damage simulation",
        },
        idempotent=True,
    )

    source_balance = request(
        inventory + f"valuation/?warehouse_id={source}"
    )[0]

    destination_balance = request(
        inventory
        + f"valuation/?warehouse_id={destination}"
    )[0]

    assert (
        Decimal(source_balance["on_hand"])
        == 26
    )

    assert (
        Decimal(source_balance["inventory_value"])
        == 332800
    )

    assert (
        Decimal(destination_balance["on_hand"])
        == 10
    )

    assert (
        Decimal(destination_balance["inventory_value"])
        == 128000
    )

    for warehouse in [source, destination]:
        reconciliations = request(
            inventory
            + f"reconciliation/?warehouse_id={warehouse}"
        )

        assert reconciliations

        assert all(
            row["is_consistent"]
            for row in reconciliations
        )

    print("\nSource warehouse:")
    print(json.dumps(source_balance, indent=2))

    print("\nDestination warehouse:")
    print(json.dumps(destination_balance, indent=2))

    print("\nInventory reconciliation passed.")

    # Remove test stock using explicit movements
    # rather than deleting or rewriting history.

    cleanup = input(
        "Dispose of test stock and archive product? "
        "Type YES: "
    )

    if cleanup == "YES":
        for warehouse, quantity in [
            (source, "26"),
            (destination, "10"),
        ]:
            request(
                inventory + "adjustments/",
                {
                    "warehouse_id": warehouse,
                    "lot_id": lot,
                    "quantity": quantity,
                    "direction": "decrease",
                    "reason": "Development test cleanup",
                },
                idempotent=True,
            )

            request(
                inventory + "warehouses/status/",
                {
                    "warehouse_id": warehouse,
                    "is_active": False,
                },
                idempotent=True,
            )

        request(
            catalog + f"products/{product}/status/",
            {
                "status": "inactive",
                "expected_version": 2,
            },
            method="PUT",
        )

        request(
            catalog + f"variants/{variant}/status/",
            {
                "status": "inactive",
                "expected_version": 2,
            },
            method="PUT",
        )

        request(
            catalog + f"products/{product}/status/",
            {
                "status": "archived",
                "expected_version": 3,
            },
            method="PUT",
        )

        print("Test stock resolved and product archived.")

    request("/auth/logout/", {})


if __name__ == "__main__":
    main()