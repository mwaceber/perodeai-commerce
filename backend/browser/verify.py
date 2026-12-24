"""Playwright matrix for freshly provisioned, synthetic CI clusters only."""

import json
import os
import subprocess
import threading
from decimal import Decimal
from pathlib import Path
from socketserver import ThreadingMixIn
from unittest.mock import patch
from wsgiref.simple_server import WSGIServer, make_server

from django.core.wsgi import get_wsgi_application
from django.test import override_settings


class ConcurrentServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def planning_cases():
    """Component inputs for mature histories beyond the new shop's first day."""
    from apps.insights.metrics import analyze

    rows = []
    for sku, available, lead, pending in [
        ("NORMAL", 25, 5, 0),
        ("INBOUND", 8, 12, 1),
        ("WEEKLY", 3, 2, 0),
    ]:
        rows.append(
            dict(
                variant_id=sku,
                sku=sku,
                product="Synthetic",
                variant="Sample",
                unit_code="EA",
                observed_days=30,
                units_30d="30",
                squares="30",
                lead_days=lead,
                deliveries=1,
                available=str(available),
                price=None,
                unit_cost=None,
                pending_orders=pending,
                pending_units=str(10 * pending),
            )
        )
    return analyze(dict(days=[], customers=[], stock=rows, channels=[]))["stock"]


def main():
    if (
        os.environ.get("PERODEAI_BROWSER_FIXTURE") != "fresh-docker-16"
        or os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("DB_HOST") != "127.0.0.1"
        or os.environ.get("DJANGO_SETTINGS_MODULE") != "config.settings.development"
    ):
        raise SystemExit("Use scripts/ci/verify_local.sh with RUN_PLAYWRIGHT=1.")
    app = get_wsgi_application()
    from apps.portal import billpay
    from tests.integration import test_business_management as auth
    from tests.integration import test_procurement as procurement
    from tests.integration import test_sales as sales
    from tests.integration import test_store as store
    from tests.integration.test_finance_commerce import trial_balance
    from tests.integration.test_integrity import assert_integrity
    from tests.integration.test_inventory import balance, command, create_warehouse
    from tests.integration.test_workspace_browser import QuietHandler

    class MatrixHandler(QuietHandler):
        def get_environ(self):
            # Model a single shared shop IP for all 30 browser logins. The
            # independent pytest suite exercises its own loopback rate windows.
            env = super().get_environ()
            env["REMOTE_ADDR"] = "192.0.2.207"
            return env

    shops = {}
    observations = set()

    def synthetic_evidence(org, action, order, body):
        if str(org) not in shops or Decimal(order["amount"]) != 25000:
            raise AssertionError("Unexpected shop or provider amount")
        if action == "bill":
            return {"reference": order["reference"]}
        if action == "collect":
            status = "SUCCESS"
        elif action == "sync":
            status = "SUCCESS" if org in observations else "REVERSED"
            observations.add(org)
        else:
            raise AssertionError("Unexpected synthetic provider request")
        return {
            "reference": order["reference"],
            "status": status,
            "amount": "25000",
            "payment": "SYNTHETIC",
            "currency": "TZS",
        }

    with (
        patch.object(billpay, "evidence", synthetic_evidence),
        override_settings(
            DEBUG=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
        ),
        make_server(
            "127.0.0.1",
            0,
            app,
            server_class=ConcurrentServer,
            handler_class=MatrixHandler,
        ) as server,
    ):
        fixture = procurement.configure_supplier(sales.prepare())
        owner = fixture["owner"]
        create_warehouse(owner, fixture["org"], code="ZZEMPTY")
        inbound = procurement.placed_order(fixture, 5)
        initial_orders = procurement.read(fixture, "orders")
        other = auth.create_business(owner)
        customer = command(
            owner,
            fixture["sales"],
            "customers/create/",
            {"display_name": "Synthetic buyer"},
        ).json()["customer_id"]
        sale = sales.confirmed_sale(fixture, 2, customer_id=customer)
        cash = [{"method": "cash", "amount": "25000.00"}]
        if sales.complete(fixture, sale, cash).status_code != 201:
            raise SystemExit("Could not create synthetic sale")
        if (
            command(
                owner,
                f"/api/v1/organizations/{fixture['org']}/insights/",
                "events/",
                {
                    "kind": "review",
                    "channel": "store",
                    "text": "Sio nzuri huduma PRIVATE_EXAMPLE",
                    "language": "sw",
                    "consent": True,
                },
            ).status_code
            != 201
        ):
            raise SystemExit("Could not create synthetic review")
        for entry in [
            dict(kind="spend", amount="2600.00"),
            dict(kind="attribution", sale_id=sale),
        ]:
            response = command(
                owner,
                f"/api/v1/organizations/{fixture['org']}/insights/",
                "events/",
                dict(channel="web", campaign="REVIEW", consent=True, **entry),
            )
            if response.status_code != 201:
                raise SystemExit("Synthetic campaign event failed")
        cashiers = []
        org = fixture["org"]
        branch = owner.get(f"/api/v1/organizations/{org}/branches/").json()[0]["id"]
        for _ in range(6):
            member, _, email = auth.create_actor()
            _, token = auth.invite_existing(
                owner, org, email, role="staff", scope="assigned", branch_ids=[branch]
            )
            if auth.accept_invitation(member, token).status_code != 201:
                raise SystemExit("Failed to assign synthetic cashier")
            cashiers.append(email)
        storefronts = []
        for _ in range(6):
            shop = store.setup(quantity=1)
            shop["finance"] = f"/api/v1/organizations/{shop['org']}/accounting/"
            if (
                command(shop["owner"], shop["finance"], "enable/", {}).status_code
                != 201
            ):
                raise SystemExit("Synthetic store accounting unavailable")
            if store.manage(shop, "publish", shop["publish"]).status_code != 201:
                raise SystemExit("Synthetic store cannot publish")
            procurement.configure_supplier(shop)
            po = procurement.placed_order(shop, 5)
            dest = create_warehouse(shop["owner"], shop["org"], code="SECOND")
            manager, _, manager_email = auth.create_actor()
            branch = (
                shop["owner"]
                .get(f"/api/v1/organizations/{shop['org']}/branches/")
                .json()[0]["id"]
            )
            _, token = auth.invite_existing(
                shop["owner"],
                shop["org"],
                manager_email,
                role="manager",
                scope="assigned",
                branch_ids=[branch],
            )
            if auth.accept_invitation(manager, token).status_code != 201:
                raise SystemExit("Manager invitation failed")
            shop["dest"] = dest
            shops[str(shop["org"])] = shop
            storefronts.append(
                {
                    "org": str(shop["org"]),
                    "actor": str(shop["owner_id"]),
                    "order": str(po),
                    "warehouse": str(shop["warehouse"]),
                    "dest": str(dest),
                    "manager": manager_email,
                    "lot": str(shop["lot"]),
                    "email": shop["owner"].get("/api/v1/auth/me/").json()["email"],
                    "slug": shop["base_url"].split("/")[-2],
                }
            )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            subprocess.run(
                ["node", Path(__file__).with_name("workspace.cjs")],
                check=True,
                timeout=480,
                env={
                    k: os.environ[k]
                    for k in ("HOME", "PATH", "PLAYWRIGHT_BROWSERS_PATH")
                    if k in os.environ
                },
                input=json.dumps(
                    {
                        "port": server.server_port,
                        "email": owner.get("/api/v1/auth/me/").json()["email"],
                        "password": auth.PASSWORD,
                        "cashiers": cashiers,
                        "inbound": str(inbound),
                        "shops": storefronts,
                        "planning": planning_cases(),
                        "org": str(fixture["org"]),
                        "other": str(other),
                    }
                ),
                text=True,
            )
            if (
                Decimal(balance(fixture)["on_hand"]) != 2
                or procurement.read(fixture, "orders") != initial_orders
                or len(sales.read(fixture, "transactions")) != 7
            ):
                raise SystemExit("Cashier replay mismatch")
            print(
                "PASS one stock withdrawal and receipt per interrupted cashier checkout"
            )
            for shop in shops.values():
                (sale,) = sales.read(shop, "transactions")
                if (
                    Decimal(balance(shop)["on_hand"]) != 0
                    or Decimal(balance(shop | {"warehouse": shop["dest"]})["on_hand"])
                    != 0
                    or len(sales.read(shop, "payments", sale["id"])) != 2
                    or Decimal(sale["net_received"]) != 0
                    or Decimal(sale["net_revenue"]) != 0
                    or trial_balance(shop)["MOBILE"] != (25000, 25000)
                ):
                    raise SystemExit("Unexpected reversal or stock position")
                assert_integrity(shop)
            print(
                "PASS six shops with one sale, one return, one refund and balanced journals each"
            )
        finally:
            server.shutdown()
            thread.join(timeout=5)


if __name__ == "__main__":
    main()
