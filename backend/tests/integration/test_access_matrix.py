"""Real authenticated request boundaries in the disposable CI cluster."""

import os
import re
from uuid import uuid4

import pytest
from django.conf import settings
from django.urls import get_resolver

from tests.integration import test_business_management as auth
from tests.integration import test_procurement as purchases
from tests.integration import test_sales as sales
from tests.integration.test_inventory import command
from tests.unit.test_route_policy import PUBLIC, api_routes

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_SALES_TESTS") != "1",
        reason="Synthetic CI cluster only.",
    ),
]


def endpoint(route, fixture):
    target = fixture["product" if "/products/" in route else "variant"]
    path = route.replace("{organization_id}", str(fixture["org"])).replace(
        "{resource_id}", str(target)
    )
    return "/api/v1/" + re.sub(r"{\w+}", lambda _: str(uuid4()), path)


def test_organization_reads_exclude_nonmembers_and_revoked_managers():
    f = purchases.prepare()
    base = f"/api/v1/organizations/{f['org']}/"
    owner = f["owner"]
    assert command(owner, base + "accounting/", "enable/", {}).status_code == 201
    order = purchases.placed_order(f, 10)
    assert purchases.receive(f, order, 10).status_code == 201
    sale = sales.confirmed_sale(f, 1)
    assert sales.complete(f, sale).status_code == 201
    assert owner.get(base + "accounting/journals/").json()
    branch = owner.get(base + "branches/").json()[0]["id"]
    day = owner.get(base + "insights/overview/").json()["date"]
    manager, principal, email = auth.create_actor()
    routes = [
        route
        for verb, route, _ in api_routes(get_resolver())
        if verb == "get" and route.startswith("organizations/{organization_id}/")
    ]
    assert "organizations/{organization_id}/sales/transactions/" in routes

    def check_denied():
        assert manager.get(auth.AUTH + "me/").status_code == 200
        denied = {}
        for route in routes:
            query = {"date": day} if route.endswith("insights/trading-day/") else {}
            response = manager.get(endpoint(route, f), query)
            if response.status_code != 403:
                denied[route] = response.status_code
        assert not denied

    check_denied()
    _, token = auth.invite_existing(
        owner, f["org"], email, role="manager", scope="assigned", branch_ids=[branch]
    )
    assert auth.accept_invitation(manager, token).status_code == 201
    assert manager.get(base + "branches/").status_code == 200
    assert manager.get(base + "retail/counter/options/").status_code == 200
    assert (
        auth.write(
            owner,
            base + f"members/{principal}/",
            auth.member_payload("manager", status="revoked", scope="assigned"),
            method="put",
        ).status_code
        == 204
    )
    check_denied()


def test_authenticated_actor_binding_and_stale_factor_precede_dispatch():
    f = sales.prepare()
    client = f["owner"]
    token = client.get(auth.AUTH + "csrf/").json()["csrf_token"]
    routes = [
        (verb, route)
        for verb, route, _ in api_routes(get_resolver())
        if (verb, route) not in PUBLIC
    ]
    assert (
        "post",
        "organizations/{organization_id}/insights/reviews/classify/",
    ) in routes

    def send(verb, route, actor):
        return client.generic(
            verb.upper(),
            endpoint(route, f),
            data="{}",
            content_type="application/json",
            HTTP_X_CSRFTOKEN=token,
            HTTP_WORKSPACE_ACTOR=str(actor),
        )

    for verb, route in routes:
        response = send(verb, route, uuid4())
        assert response.status_code == 403, (verb, route, response.status_code)
    assert client.get(auth.AUTH + "me/").status_code == 200
    # Reproduce an expired proof in the disposable test session. Real TOTP
    # enrollment and step-up are exercised in test_authentication.
    session = client.session
    session["factor_verified"] = True
    session["factor_verified_at"] = 0
    session.save()
    assert settings.AUTH_FACTOR_FRESH_SECONDS > 0
    for verb, route in routes:
        if verb == "get" or route in {"auth/step-up/", "auth/logout/"}:
            continue
        response = send(verb, route, f["owner_id"])
        assert response.status_code == 403, (verb, route, response.status_code)
        assert response.json()["error"]["code"] == "verification_required", (
            verb,
            route,
        )


# Freeze the permission expectations independently of the database grants.
# Any newly added GET must have a reviewed set of permitted roles.
ALL_MEMBERS = {"owner", "admin", "manager", "staff", "analyst"}
LEADS = {"owner", "admin"}
READ_GROUPS = [
    (
        ALL_MEMBERS,
        """
        / branches/ settings/
        catalog/attributes/ catalog/categories/ catalog/products/ catalog/units/
        catalog/products/{resource_id}/attributes/ catalog/products/{resource_id}/media/
        catalog/products/{resource_id}/variants/ catalog/variants/
        catalog/variants/{resource_id}/attributes/ catalog/variants/{resource_id}/identifiers/
        catalog/variants/{resource_id}/prices/
        inventory/balances/ inventory/items/ inventory/lots/ inventory/movements/
        inventory/reorder/ inventory/reservations/ inventory/warehouses/
        procurement/orders/ procurement/orders/lines/ procurement/receipts/ procurement/receipts/lines/
        sales/lines/ sales/returns/ sales/transactions/ retail/counter/receipts/
    """,
    ),
    (
        ALL_MEMBERS - {"analyst"},
        "sales/customers/ sales/payments/ retail/counter/options/",
    ),
    (
        LEADS | {"manager"},
        """
        procurement/orders/costs/ procurement/quotes/ procurement/receipts/costs/
        procurement/returns/ procurement/suppliers/
    """,
    ),
    (
        LEADS,
        """
        accounting/accounts/ accounting/journals/ accounting/settings/ accounting/trial-balance/
        audit-events/ invitations/ members/ ownership-transfers/
        catalog/events/ catalog/suppliers/ catalog/variants/{resource_id}/cost-history/
        catalog/variants/{resource_id}/suppliers/
        insights/overview/ insights/trading-day/
        inventory/audit/ inventory/reconciliation/ inventory/valuation/
        procurement/credits/ procurement/invoices/ procurement/payments/ procurement/suppliers/performance/
        retail/options/ sales/events/ sales/profit/ sales/reconciliation/
    """,
    ),
]


def test_each_organization_get_matches_active_role_grants():
    prefix = "organizations/{organization_id}/"
    routes = {
        route.removeprefix(prefix) or "/"
        for verb, route, _ in api_routes(get_resolver())
        if verb == "get" and route.startswith(prefix)
    }
    expected = {}
    for roles, group in READ_GROUPS:
        for resource in group.split():
            assert resource not in expected
            expected[resource] = roles
    assert set(expected) == routes
    f = purchases.prepare()
    base = f"/api/v1/organizations/{f['org']}/"
    owner = f["owner"]
    assert command(owner, base + "accounting/", "enable/", {}).status_code == 201
    order = purchases.placed_order(f, 10)
    assert purchases.receive(f, order, 10).status_code == 201
    sale = sales.confirmed_sale(f, 1)
    assert (
        sales.complete(f, sale, [{"method": "cash", "amount": "25000.00"}]).status_code
        == 201
    )
    branch = owner.get(base + "branches/").json()[0]["id"]
    day = owner.get(base + "insights/overview/").json()["date"]
    mismatches = []
    for role in sorted(ALL_MEMBERS):
        if role == "owner":
            client = owner
        else:
            client, _, email = auth.create_actor()
            scope = (
                {} if role == "admin" else {"scope": "assigned", "branch_ids": [branch]}
            )
            _, token = auth.invite_existing(owner, f["org"], email, role=role, **scope)
            assert auth.accept_invitation(client, token).status_code == 201
        for resource, roles in expected.items():
            path = endpoint(prefix + resource.lstrip("/"), f)
            query = {}
            if resource == "insights/trading-day/":
                query = {"date": day}
            if resource in {
                "sales/lines/",
                "sales/returns/",
                "sales/payments/",
                "sales/events/",
            }:
                query = {"sale_id": sale}
            if resource in {
                "procurement/orders/lines/",
                "procurement/receipts/",
                "procurement/receipts/lines/",
                "procurement/receipts/costs/",
                "procurement/returns/",
                "procurement/invoices/",
                "procurement/payments/",
                "procurement/credits/",
            }:
                query = {"purchase_order_id": order}
            response = client.get(path, query)
            required = 200 if role in roles else 403
            if response.status_code != required:
                mismatches.append((role, resource, required, response.status_code))
    assert not mismatches, str(mismatches)


def test_live_demotion_restricts_reports_and_own_receipts_without_relogin():
    f = sales.prepare()
    org, owner = f["org"], f["owner"]
    base = f"/api/v1/organizations/{org}/"
    branches = base + "branches/"
    main = owner.get(branches).json()[0]["id"]
    second = auth.write(owner, branches, {"code": "OTHER", "name": "Other"}).json()[
        "id"
    ]
    other = f | {
        "warehouse": sales.create_warehouse(owner, org, branch_id=second, code="OTHER")
    }
    assert sales.receipt(other, 3, 12800).status_code == 201
    client, principal, email = auth.create_actor()
    _, token = auth.invite_existing(owner, org, email, role="admin")
    assert auth.accept_invitation(client, token).status_code == 201
    ids = []
    for location in [f, other]:
        sale = sales.confirmed_sale(location, client=client)
        payment = [{"method": "cash", "amount": "25000.00"}]
        assert sales.complete(location, sale, payment, client=client).status_code == 201
        ids.append(sale)
    receipts = base + "retail/counter/receipts/"
    register = base + "retail/register/"
    assert {i["sale_id"] for i in client.get(receipts).json()["items"]} == set(ids)
    assert {
        i["id"]
        for i in auth.write(client, register, {"resource": "sales"}).json()["items"]
    } == set(ids)
    for index, branch in enumerate([main, second]):
        assert (
            auth.write(
                owner,
                base + f"members/{principal}/",
                auth.member_payload("staff", scope="assigned", branch_ids=[branch]),
                method="put",
            ).status_code
            == 204
        )
        assert auth.write(client, register, {"resource": "sales"}).status_code == 403
        assert client.get(base + "accounting/journals/").status_code == 403
        assert [i["sale_id"] for i in client.get(receipts).json()["items"]] == [
            ids[index]
        ]
        assert client.get(receipts, {"sale_id": ids[1 - index]}).status_code == 403
        assert client.get(receipts, {"sale_id": ids[index]}).status_code == 200
