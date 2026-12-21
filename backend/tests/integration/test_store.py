import os
import threading
import time
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from wsgiref.simple_server import make_server
from zoneinfo import ZoneInfo

import pytest
from django.core.wsgi import get_wsgi_application
from django.test import override_settings

from apps.portal import billpay
from tests.integration import test_business_management as auth
from tests.integration import test_sales as sales
from tests.integration.test_finance_commerce import trial_balance
from tests.integration.test_integrity import assert_integrity, compete
from tests.integration.test_inventory import command
from tests.integration.test_retail import endpoint
from tests.integration.test_workspace_browser import QuietHandler, browser

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("CI_INSIGHTS_TESTS") != "1",
        reason="Synthetic cluster only",
    ),
]


def manage(f, action, data, key=None, client=None):
    return auth.write(
        client or f["owner"],
        endpoint(f["org"]) + "shop/" + action + "/",
        {"confirmed": True, **data} if action != "review" else data,
        HTTP_RETAIL_ACTOR=str(f["owner_id"]),
        HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
    )


def setup():
    f = sales.prepare()
    settings = manage(f, "review", {"section": "settings"}).json()
    f["base_url"] = "/api/v1/stores/" + settings["slug"] + "/"
    f["guest"] = auth.new_client()
    f["publish"] = {
        "revision": 0,
        "warehouse_id": f["warehouse"],
        "introduction": "Shop with us",
        "published": True,
        "delivery": True,
    }
    return f


def guest(f, action, body):
    return auth.write(f["guest"], f["base_url"] + action + "/", body)


def open_store(f):
    assert manage(f, "publish", f["publish"]).status_code == 201
    catalog = guest(f, "catalog", {}).json()
    item = catalog["items"][0]
    assert "lot_id" not in item and "cost" not in str(item)
    return {
        "ticket": str(uuid4()),
        "currency": "TZS",
        "revision": 1,
        "buyer": "Test buyer",
        "phone": "255700000000",
        "address": "Test shop",
        "consent": False,
        "confirmed": True,
        "total": "50000",
        "lines": [{"id": item["id"], "price": item["price"], "quantity": "2"}],
    }


def test_order_consent_campaign_isolation_and_fulfilment():
    f = setup()
    assert guest(f, "catalog", {}).status_code == 403
    order = open_store(f)
    assert manage(f, "publish", f["publish"]).status_code == 409
    assert (
        manage(
            f,
            "campaign",
            {"code": "JULY", "title": "July", "active": True, "revision": 0},
        ).status_code
        == 201
    )
    assert manage(f, "spend", {"code": "JULY", "amount": "100"}).status_code == 201
    event = {
        "visitor": str(uuid4()),
        "campaign": "JULY",
        "kind": "view",
        "consent": True,
    }
    assert guest(f, "event", event | {"consent": False}).status_code == 400
    for kind in ["view", "cart", "cart"]:
        assert guest(f, "event", event | {"kind": kind}).status_code == 200
    assert guest(f, "order", order | {"total": "1"}).status_code == 409
    assert guest(f, "order", order | {"lines": order["lines"] * 2}).status_code == 400
    order.update(consent=True, campaign="JULY")
    receipt = guest(f, "order", order).json()
    assert receipt["state"] == "requested"
    assert guest(f, "order", order).json()["id"] == receipt["id"]
    assert guest(f, "order", order | {"buyer": "Other"}).status_code == 409
    assert sales.read(f, "transactions") == []
    other = setup()
    open_store(other)
    ticket = {"ticket": order["ticket"]}
    assert guest(other, "track", ticket).json() == {"state": "unknown"}
    assert "phone" not in guest(f, "track", ticket).json()
    oid = {"order_id": receipt["id"]}
    assert manage(other, "fulfil", oid | {"state": "accepted"}).status_code == 403
    assert manage(f, "fulfil", oid | {"state": "fulfilled"}).status_code == 409
    key = str(uuid4())

    def accept(client):
        return manage(f, "fulfil", oid | {"state": "accepted"}, key, client)

    assert sorted(compete(f["owner"], [accept, accept])) == [200, 201]
    assert len(sales.read(f, "transactions")) == 1
    assert manage(f, "fulfil", oid | {"state": "cancelled"}, key).status_code == 409
    for state in ["ready", "dispatched"]:
        assert manage(f, "fulfil", oid | {"state": state}).status_code == 201
    assert manage(f, "fulfil", oid | {"state": "fulfilled"}).status_code == 409
    (campaign,) = manage(f, "review", {"section": "campaigns"}).json()["items"]
    assert campaign["orders"] == campaign["views"] == campaign["carts"] == 1
    assert Decimal(campaign["revenue"]) == 50000 and Decimal(campaign["spend"]) == 100
    overview = (
        f["owner"].get(f"/api/v1/organizations/{f['org']}/insights/overview/").json()
    )
    web = next(r for r in overview["channels"] if r["campaign"] == "JULY")
    assert web["orders"] == web["views"] == web["carts"] == 1
    assert overview["journeys"] == [
        {
            "campaign": "JULY",
            "started": 1,
            "progressed": 1,
            "out_of_order": 0,
            "progress_pct": "100.0000",
        }
    ]
    assert Decimal(web["cart_to_order_pct"]) == 100
    assert manage(f, "fiscal", oid | {"reference": "SYNTHETIC-ONLY"}).status_code == 201
    assert (
        manage(
            f, "publish", f["publish"] | {"revision": 1, "published": False}
        ).status_code
        == 201
    )
    assert guest(f, "catalog", {}).status_code == 403
    assert guest(f, "track", ticket).json()["state"] == "dispatched"
    assert_integrity(f)


@pytest.mark.parametrize("method", ["bank_transfer", "mobile_money"])
def test_provider_verification_and_statement_matching(monkeypatch, method):
    f = setup()
    f["finance"] = f"/api/v1/organizations/{f['org']}/accounting/"
    assert command(f["owner"], f["finance"], "enable/", {}).status_code == 201
    order = open_store(f)
    order["address"] = ""
    result = guest(f, "order", order).json()
    oid = {"order_id": result["id"]}
    ref = result["id"].replace("-", "")[:20].upper()
    assert manage(f, "fulfil", oid | {"state": "accepted"}).status_code == 201
    assert manage(f, "fulfil", oid | {"state": "ready"}).status_code == 201
    monkeypatch.setenv("CLICKPESA_ENABLED", "0")
    assert manage(f, "bill", oid).status_code == 400
    for name, val in {
        "ENABLED": "1",
        "ORGANIZATION": str(f["org"]),
        "CLIENT_ID": "local-test",
        "API_KEY": uuid4().hex,
    }.items():
        monkeypatch.setenv("CLICKPESA_" + name, val)
    provider = {
        "clientId": "local-test",
        "orderReference": ref,
        "paymentReference": "PAID87",
        "status": "SUCCESS",
        "collectedAmount": 50000,
        "collectedCurrency": "TZS",
    }
    bills = []

    def fake(verb, path, headers, payload=None, **kwargs):
        if path == "generate-token":
            return {"token": "Bearer " + uuid4().hex}
        if path == "billpay/" + ref:
            return bills[0] if bills else None
        if path == "billpay/create-order-control-number":
            bills.append(payload | {"billPayNumber": payload["billReference"]})
            return bills[0]
        assert path == "payments/" + ref
        return [provider]

    monkeypatch.setattr(billpay, "call", fake)
    k = str(uuid4())

    # A dropped response can leave a remote bill without a local commit.
    # The next attempt must look it up before issuing a second request.
    def lost_response(*args, **kwargs):
        result = fake(*args, **kwargs)
        if args[1] == "billpay/create-order-control-number":
            raise billpay.CommercialUnavailable()
        return result

    monkeypatch.setattr(billpay, "call", lost_response)
    assert manage(f, "bill", oid, k).status_code == 503
    assert guest(f, "track", {"ticket": order["ticket"]}).json()["bill_number"] is None
    monkeypatch.setattr(billpay, "call", fake)
    assert manage(f, "bill", oid, k).status_code == 201
    assert manage(f, "bill", oid, k).status_code == 200 and len(bills) == 1
    collect = oid | {"method": method, "payment": "PAID87"}
    for field, bad in [
        ("status", "PENDING"),
        ("clientId", "another"),
        ("orderReference", "wrong"),
        ("collectedAmount", 1),
        ("collectedCurrency", "USD"),
    ]:
        old = provider[field]
        provider[field] = bad
        assert manage(f, "collect", collect).status_code == 400
        provider[field] = old
    provider["status"] = "REVERSED"
    assert manage(f, "collect", collect).status_code == 400
    provider["status"] = "SETTLED"
    assert manage(f, "collect", collect).status_code == 201
    assert manage(f, "collect", collect).status_code == 409
    assert manage(f, "sync", oid).json()["provider_status"] == "SETTLED"
    if method == "mobile_money":
        assert manage(f, "fulfil", oid | {"state": "fulfilled"}).status_code == 201
    assert len(manage(f, "review", {"section": "unsettled"}).json()["items"]) == 1
    entry = oid | {
        "method": method,
        "reference": "PAID87",
        "currency": "TZS",
        "gross": "50000",
        "fee": "100",
        "net": "49900",
        "settled_on": datetime.now(ZoneInfo("Africa/Dar_es_Salaam")).date().isoformat(),
    }
    future = (
        datetime.now(ZoneInfo("Africa/Dar_es_Salaam")).date() + timedelta(days=1)
    ).isoformat()
    bad_rows = [
        entry | {field: wrong}
        for field, wrong in (
            ("reference", "unknown"),
            ("fee", "1"),
            ("currency", "USD"),
            ("settled_on", future),
            ("order_id", str(uuid4())),
            ("method", "bank_transfer" if method == "mobile_money" else "mobile_money"),
        )
    ]
    assert manage(f, "settlements", {"entries": bad_rows}).json()["matched"] == 0
    batch = {"entries": [entry | {"net": "1"}, entry]}
    key = str(uuid4())
    matched = manage(f, "settlements", batch, key).json()
    assert matched["matched"] == 1 and matched["exceptions"] == ["1 mismatch"]
    assert manage(f, "settlements", batch, key).json()["replayed"]
    assert manage(f, "settlements", batch).json()["matched"] == 0
    assert manage(f, "review", {"section": "unsettled"}).json()["items"] == []
    assert guest(f, "track", {"ticket": order["ticket"]}).json()["bill_number"] is None
    provider["status"] = "REVERSED" if method == "bank_transfer" else "REFUNDED"
    key = str(uuid4())
    assert manage(f, "sync", oid, key).json()["provider_status"] == provider["status"]
    assert manage(f, "sync", oid, key).json()["replayed"]
    (watch,) = manage(f, "review", {"section": "watch"}).json()["items"]
    assert watch["provider_status"] == provider["status"]
    provider["status"] = "SUCCESS"
    assert manage(f, "sync", oid).json()["provider_status"] == watch["provider_status"]
    assert manage(f, "fulfil", oid | {"state": "fulfilled"}).status_code == 409
    assert manage(f, "reverse", oid).status_code == 409
    (row,) = manage(f, "review", {"section": "orders"}).json()["items"]
    sale = row["sale_id"]
    line = sales.read(f, "lines", sale)[0]
    assert (
        sales.command(
            f["owner"],
            f["sales"],
            "returns/record/",
            {
                "sale_id": sale,
                "sale_line_id": line["id"],
                "quantity": "2",
                "restock": True,
                "reason": "Goods returned",
            },
        ).status_code
        == 201
    )
    key = str(uuid4())
    assert manage(f, "reverse", oid, key).json()["provider_status"] == "credited"
    assert manage(f, "reverse", oid, key).json()["replayed"]
    assert manage(f, "reverse", oid).status_code == 409
    assert len(sales.read(f, "payments", sale)) == 2
    assert trial_balance(f)["MOBILE" if method == "mobile_money" else "BANK"] == (
        50000,
        50000,
    )
    assert_integrity(f)


def test_fiscal_workpaper_is_scoped_and_never_issues():
    f = setup()
    order = open_store(f)
    oid = guest(f, "order", order).json()["id"]
    sale = manage(f, "fulfil", {"order_id": oid, "state": "accepted"}).json()["sale_id"]

    def send(client, body):
        return auth.write(
            client["owner"],
            endpoint(client["org"]) + "shop/fiscal-preview/",
            {"sale_id": sale, **body},
        )

    assert send(setup(), {}).status_code == 403
    assert "seller_tin" in send(f, {}).json()["review"]
    tax = {"line": 1, "category": "Reviewed", "included_vat": "100"}
    data = {
        "seller_tin": "test",
        "seller_vrn": "test",
        "seller_name": "example",
        "buyer_required": False,
        "taxes": [tax],
    }
    draft = send(f, data).json()
    assert draft["review"] == [] and not draft["can_submit"]
    assert Decimal(draft["exclusive"]) == 49900 and "seller_tin" not in draft
    assert send(f, data | {"taxes": [tax, tax]}).status_code == 400
    assert (
        send(f, data | {"taxes": [tax | {"included_vat": "50001"}]}).status_code == 400
    )
    assert "buyer_tin" in send(f, data | {"buyer_required": True}).json()["review"]
    assert (
        manage(f, "fiscal", {"order_id": oid, "reference": "EXAMPLE"}).status_code
        == 201
    )
    assert "already_referenced" in send(f, data).json()["review"]


def test_reprice_rejects_stale_acceptance_and_allows_decline():
    f = setup()
    order = open_store(f)
    oid = {"order_id": guest(f, "order", order).json()["id"]}
    assert (
        sales.create_price(
            f["owner"],
            sales.catalog_url(f["org"]),
            f["variant"],
            revision=2,
            price="26000.0000",
        ).status_code
        == 201
    )
    assert manage(f, "fulfil", oid | {"state": "accepted"}).status_code == 409
    assert sales.read(f, "transactions") == []
    assert manage(f, "fulfil", oid | {"state": "cancelled"}).status_code == 201
    assert guest(f, "track", {"ticket": order["ticket"]}).json()["state"] == "cancelled"
    assert_integrity(f)


@pytest.mark.skipif(
    not os.getenv("TEST_CHROMEDRIVER") or not os.getenv("TEST_CHROME"),
    reason="Chromium required",
)
@override_settings(DEBUG=False)
def test_mobile_shop_recovers_order_after_lost_response():
    f = setup()
    email = f["owner"].get("/api/v1/auth/me/").json()["email"]
    slug = f["base_url"].split("/")[-2]
    with (
        make_server(
            "127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHandler
        ) as server,
        browser() as call,
    ):
        threading.Thread(target=server.serve_forever, daemon=True).start()
        host = f"http://127.0.0.1:{server.server_port}"

        def js(code, *args):
            return call(
                "/execute/sync",
                {
                    "script": "const get=id=>document.getElementById(id);" + code,
                    "args": args,
                },
            )

        def wait(expr):
            for _ in range(100):
                if js(f"return !!({expr})"):
                    return
                time.sleep(0.1)
            details = js(
                "return ['shop-message','cart-error','task-error','task-note','outcome'].map(id=>get(id)?.textContent)"
            )
            pytest.fail(f"Timed out waiting for {expr} {details}")

        def online(mode):
            wait(
                "!get('workspace').hidden && get('grid').textContent.includes('Fragrance')"
            )
            js("document.querySelector('[data-task=online]').click()")
            wait("get('op-warehouse')")
            js(
                "get('operation').value=arguments[0];get('operation').dispatchEvent(new Event('change'))",
                mode,
            )

        def choose(field, val):
            wait(f"get('{field}')")
            js(
                "const n=get(arguments[0]);n.value=arguments[1];n.dispatchEvent(new Event('change'))",
                field,
                val,
            )

        def save(result):
            js("get('operation-confirm').click();get('task-form').requestSubmit()")
            wait(f"get('outcome').textContent.includes('{result}')")

        try:
            call("/url", {"url": host + "/"})
            wait("!get('welcome').hidden")
            js(
                "const f=get('login');f.email.value=arguments[0];f.password.value=arguments[1];f.requestSubmit()",
                email,
                auth.PASSWORD,
            )
            online("settings")
            choose("op-warehouse", str(f["warehouse"]))
            js("get('op-publish').click()")
            save("Store settings saved")
            online("campaigns")
            choose("op-record", "+")
            js(
                "get('op-code').value='SHOP';get('op-campaign-title').value='Launch';get('op-active').click()"
            )
            save("Campaign saved")
            call(
                "/goog/cdp/execute",
                {
                    "cmd": "Emulation.setDeviceMetricsOverride",
                    "params": {
                        "width": 375,
                        "height": 850,
                        "deviceScaleFactor": 1,
                        "mobile": True,
                    },
                },
            )
            url = host + "/store/" + slug + "/?campaign=SHOP"
            call("/url", {"url": url + "&lang=sw"})
            wait("document.querySelector('#products button')")
            js("get('compare').click()")
            assert js(
                "return get('comparison').textContent.includes('Bei ya chini') && document.documentElement.lang==='sw'"
            )
            js("document.querySelector('#products button').click()")
            assert js(
                "return get('cart-total').textContent.includes('Jumla') && document.documentElement.scrollWidth===375"
            )
            js("document.querySelector('#items button').click()")
            call("/url", {"url": url})
            wait("document.querySelector('#products button')")
            assert js(
                "return getComputedStyle(document.querySelector('#products strong')).color !== getComputedStyle(document.querySelector('#products article')).backgroundColor"
            )
            js(
                "get('consent').click();document.querySelector('#products button').click()"
            )
            assert js(
                "return document.documentElement.scrollWidth===375 && !get('order').hidden"
            )
            js("""
                const real=window.fetch;
                window.fetch=async (...args)=>{
                    const response=await real(...args);
                    if(String(args[0]).endsWith('/order/') && response.ok) {
                        window.dropped=true;
                        throw new TypeError('Simulated disconnect');
                    }
                    return response;
                };
                const f=get('order').elements;
                f.buyer.value='Buyer'; f.phone.value='255700000000'; f.confirmed.click();
                get('order').requestSubmit();
            """)
            wait("window.dropped && get('progress').textContent.includes('Waiting')")
            assert js("return !JSON.stringify(sessionStorage).includes('255700000000')")
            call("/url", {"url": url})
            wait("get('progress').textContent.includes('Waiting')")
            (row,) = manage(f, "review", {"section": "orders"}).json()["items"]
            call("/url", {"url": host + "/"})
            online("online_orders")
            choose("op-record", row["id"])
            choose("op-next", "accepted")
            save("Order accepted")
            call("/url", {"url": url})
            wait("get('progress').textContent.includes('Sale accepted')")
            call("/url", {"url": host + "/?lang=sw"})
            wait(
                "!get('workspace').hidden && get('grid').textContent.includes('Fragrance')"
            )
            js("document.querySelector('[data-view=insights]').click()")
            wait("document.querySelectorAll('#evidence details').length===9")
            assert js("return get('evidence').textContent.includes('Malalamiko')")
            js(
                "document.querySelector('[data-view=lookup]').click();get('lookup').query.value='tafuta Fragrance';get('lookup').requestSubmit()"
            )
            wait("document.querySelector('#matches button')")
            js("document.querySelector('#matches button').click()")
            wait("get('retail').open && !get('task-form').hidden")
            assert js("return !get('cart').childElementCount")
            (campaign,) = manage(f, "review", {"section": "campaigns"}).json()["items"]
            assert campaign["orders"] == campaign["views"] == campaign["carts"] == 1
        finally:
            server.shutdown()


def test_paused_campaign_and_no_consent_exclude_attribution():
    f = setup()
    order = open_store(f)
    c = {"code": "SHOP", "revision": 0, "title": "Store opening", "active": True}
    assert manage(f, "campaign", c).status_code == 201
    assert guest(f, "catalog", {"search": "does not match"}).json()["items"] == []
    assert guest(f, "order", order | {"campaign": "SHOP"}).status_code == 200
    assert (
        manage(f, "campaign", c | {"active": False, "revision": 1}).status_code == 201
    )
    assert guest(f, "catalog", {"campaign": "SHOP"}).json()["campaign"] is None
    assert (
        guest(
            f,
            "event",
            {
                "kind": "view",
                "consent": True,
                "visitor": str(uuid4()),
                "campaign": "SHOP",
            },
        ).status_code
        == 400
    )
    (row,) = manage(f, "review", {"section": "orders"}).json()["items"]
    assert row["campaign"] is None
    oid = {"order_id": row["id"]}
    assert manage(f, "fulfil", oid | {"state": "accepted"}).status_code == 201
    (campaign,) = manage(f, "review", {"section": "campaigns"}).json()["items"]
    assert campaign["orders"] == campaign["views"] == campaign["carts"] == 0
    assert_integrity(f)
