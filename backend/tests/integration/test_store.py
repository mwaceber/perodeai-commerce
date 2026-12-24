import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from wsgiref.simple_server import make_server
from zoneinfo import ZoneInfo

import pytest
from django.core.wsgi import get_wsgi_application
from django.db import connections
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


def setup(quantity=10):
    f = sales.prepare(quantity=quantity)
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
    assert web["requested"] == web["accepted"] == web["spend_records"] == 1
    assert web["pending"] == web["cancelled"] == web["currency_conflicts"] == 0
    assert web["consistent"] and Decimal(web["request_to_sale_pct"]) == 100
    assert Decimal(web["original_sales"]) == 50000 and Decimal(web["credits"]) == 0
    assert Decimal(web["contribution"]) == 24300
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
            return bills[0] if bills else billpay.MISSING_BILL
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
    # Force both requests past authorization and the unpaid-order preflight
    # before either sees provider evidence. Neither may hold a tenant lock.
    both_verified = threading.Barrier(2, timeout=10)

    def simultaneous(*args, **kwargs):
        response = fake(*args, **kwargs)
        if args[1] == "payments/" + ref:
            both_verified.wait()
        return response

    first = str(uuid4())
    replay = method == "mobile_money"
    second = first if replay else str(uuid4())
    with monkeypatch.context() as scoped:
        scoped.setattr(billpay, "call", simultaneous)
        results = compete(
            f["owner"],
            [
                lambda c: manage(f, "collect", collect, first, c),
                lambda c: manage(f, "collect", collect, second, c),
            ],
        )
    assert sorted(results) == ([200, 201] if replay else [201, 409])
    winner = (first, second)[results.index(201)]
    assert manage(f, "collect", collect, winner).json()["replayed"]
    assert manage(f, "collect", collect).status_code == 409
    (paid,) = manage(f, "review", {"section": "orders"}).json()["items"]
    assert len(sales.read(f, "payments", paid["sale_id"])) == 1
    account = "MOBILE" if method == "mobile_money" else "BANK"
    assert trial_balance(f)[account] == (50000, 0)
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

    def day():
        response = f["owner"].get(
            f"/api/v1/organizations/{f['org']}/insights/trading-day/",
            {"date": entry["settled_on"]},
        )
        assert response.status_code == 200
        return response.json()

    before = day()
    assert before["tender_on_date"]["provider_confirmed_orders"] == 1
    assert before["tender_on_date"]["unmatched_store_payments"] == 1
    assert before["statements_on_date"]["matches"] == 0
    assert before["payment_exceptions"][0]["unmatched"]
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
    confirmed = day()
    assert confirmed["payment_exceptions"] == []
    assert confirmed["statements_on_date"]["matches"] == 1
    assert Decimal(confirmed["statements_on_date"]["net"]) == 49900
    assert Decimal(confirmed["statements_on_date"]["fees"]) == 100
    # A stale provider read can finish after a newer reversal. Hold only
    # the old response, then verify the state returned to both operators.
    waiting = threading.Event()
    release = threading.Event()
    delayed_client = sales.concurrent_clients(f["owner"])[0]
    provider["status"] = "SUCCESS"

    def delayed(*args, **kwargs):
        response = fake(*args, **kwargs)
        if args[1] == "payments/" + ref and response[0]["status"] == "SUCCESS":
            response = [dict(response[0])]
            waiting.set()
            assert release.wait(timeout=10)
        return response

    def old_read():
        try:
            return manage(f, "sync", oid, client=delayed_client)
        finally:
            connections.close_all()

    key = str(uuid4())
    with monkeypatch.context() as scoped, ThreadPoolExecutor(max_workers=1) as pool:
        scoped.setattr(billpay, "call", delayed)
        pending = pool.submit(old_read)
        try:
            assert waiting.wait(timeout=10)
            provider["status"] = "REVERSED" if method == "bank_transfer" else "REFUNDED"
            terminal = manage(f, "sync", oid, key)
            assert terminal.status_code == 201
            assert terminal.json()["provider_status"] == provider["status"]
        finally:
            release.set()
        late = pending.result(timeout=10)
        assert late.status_code == 201
        assert late.json()["provider_status"] == provider["status"]
    assert manage(f, "sync", oid, key).json()["replayed"]
    (watch,) = manage(f, "review", {"section": "watch"}).json()["items"]
    assert watch["provider_status"] == provider["status"]
    reversed_day = day()
    assert reversed_day["statements_on_date"]["returned"] == 1
    assert reversed_day["tender_on_date"]["provider_confirmed_orders"] == 0
    assert reversed_day["payment_exceptions"][0]["returned"]
    assert not reversed_day["payment_exceptions"][0]["unmatched"]
    provider["status"] = "SUCCESS"
    assert manage(f, "sync", oid).json()["provider_status"] == watch["provider_status"]
    for action, data in [("track", {"ticket": order["ticket"]}), ("order", order)]:
        public = guest(f, action, data).json()
        assert public["payment_returned"] is True
        assert public["bill_number"] is None and public["due"] is None
        assert not {
            "phone",
            "buyer",
            "provider_status",
            "payment",
            "reference",
        }.intersection(public)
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

    def credit(client):
        return manage(f, "reverse", oid, key, client)

    assert sorted(compete(f["owner"], [credit, credit])) == [200, 201]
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
            wait("document.querySelector('#comparison a')")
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


def test_campaign_journeys_replay_late_gaps_and_automated_traffic():
    f = setup()
    open_store(f)
    campaign = {
        "code": "AUGUST",
        "title": "Synthetic August",
        "active": True,
        "revision": 0,
    }
    assert manage(f, "campaign", campaign).status_code == 201
    base = {"kind": "view", "consent": True, "campaign": "AUGUST"}
    for agent in ("Googlebot/2.1", "ExampleCrawler", "curl/8.0", "Bingbot/2.0"):
        response = auth.write(
            f["guest"],
            f["base_url"] + "event/",
            base | {"visitor": str(uuid4())},
            HTTP_USER_AGENT=agent,
        )
        assert response.status_code == 200 and response.json() == {"recorded": False}
    for steps in [
        ("view", "view", "cart", "cart"),
        ("cart", "view"),
        ("cart",),
        ("view",),
    ]:
        event = base | {"visitor": str(uuid4())}
        for step in steps:
            assert guest(f, "event", event | {"kind": step}).json() == {
                "recorded": True
            }
    url = f"/api/v1/organizations/{f['org']}/insights/journeys/"
    for days in (7, 30, 90, 365):
        result = auth.write(f["owner"], url, {"days": days})
        assert result.status_code == 200
        data = result.json()
        assert data["campaigns"] == [
            dict(
                campaign="AUGUST",
                visits=4,
                views=3,
                carts=3,
                progressed=1,
                reversed=1,
                missing_view=1,
                view_only=1,
                progress_pct="33.3333",
            )
        ]
        assert not data["limited"]
        assert (
            date.fromisoformat(data["through_date"])
            - date.fromisoformat(data["from_date"])
        ).days == days - 1
    for invalid in ({"days": 8}, {"days": 7, "visitor": str(uuid4())}, {}):
        assert auth.write(f["owner"], url, invalid).status_code == 400
    other = setup()
    assert auth.write(other["owner"], url, {"days": 7}).status_code == 403
    assert (
        auth.write(
            other["owner"],
            f"/api/v1/organizations/{other['org']}/insights/journeys/",
            {"days": 7},
        ).json()["campaigns"]
        == []
    )


def test_public_budget_scope_live_price_publication_and_stock():
    f = setup(1)
    open_store(f)
    other = setup(1)
    open_store(other)

    def offers(shop, term):
        response = guest(shop, "catalog", {"search": term})
        assert response.status_code == 200
        return response.json()

    query = "Fragrance chini ya TZS 30,000"
    (item,) = offers(f, query)["items"]
    assert item["id"] == f["variant"]
    assert offers(other, query)["items"][0]["id"] == other["variant"]
    assert offers(f, "Fragrance below TZS 25,000")["items"] == []
    mismatch = offers(f, "under USD 99999")
    assert mismatch["currency_mismatch"] and not mismatch["items"]
    assert offers(f, "under TZS 25,000.01")["items"] == [item]
    assert offers(f, "Fragrance under TZS 3,00,00")["items"] == []
    assert sales.read(f, "transactions") == []
    sale = sales.confirmed_sale(f, 1)
    assert sales.complete(f, sale).status_code == 201
    assert not offers(f, query)["items"]
    assert (
        manage(
            other, "publish", other["publish"] | {"revision": 1, "published": False}
        ).status_code
        == 201
    )
    assert guest(other, "catalog", {"search": query}).status_code == 403
