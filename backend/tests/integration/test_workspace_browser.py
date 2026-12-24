"""Opt-in loopback smoke test against disposable CI data and matching local Chrome binaries."""

import json
import os
import re
import selectors
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest
from django.core import mail
from django.core.wsgi import get_wsgi_application
from django.test import override_settings

from tests.integration import test_business_management as auth
from tests.integration import test_procurement as procurement
from tests.integration import test_sales as sales
from tests.integration.test_inventory import command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_INSIGHTS_TESTS") != "1"
        or not os.environ.get("TEST_CHROMEDRIVER")
        or not os.environ.get("TEST_CHROME"),
        reason="Requires disposable CI fixtures and ChromeDriver.",
    ),
]


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_args):
        pass


def driver_port(driver, timeout=10):
    # Read startup bytes without blocking forever on a missing newline.
    deadline = time.monotonic() + timeout
    banner = b""
    with selectors.DefaultSelector() as selector:
        selector.register(driver.stdout, selectors.EVENT_READ)
        while len(banner) < 16384:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                break
            block = os.read(driver.stdout.fileno(), 4096)
            if not block:
                break
            banner += block
            match = re.search(rb"started successfully on port ([0-9]+)[.\r\n]", banner)
            if match and driver.poll() is None:
                return int(match[1])
    return None


@contextmanager
def running_driver():
    # Only restart the disposable launcher before a browser session exists.
    # Never retry a failed application assertion or a submitted command.
    failures = []
    for _ in range(3):
        with subprocess.Popen(
            [os.environ["TEST_CHROMEDRIVER"], "--port=0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as driver:
            try:
                port = driver_port(driver)
                if port is not None:
                    yield port
                    return
                failures.append(driver.poll())
            finally:
                if driver.poll() is None:
                    driver.terminate()
                    try:
                        driver.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        driver.kill()
                        driver.wait(timeout=5)
    pytest.fail(f"ChromeDriver did not start. Exit codes (None for timeout) {failures}")


@contextmanager
def browser():
    with running_driver() as port:
        opener = build_opener(ProxyHandler({}))

        def call(path, data=None, method=None):
            request = Request(
                f"http://127.0.0.1:{port}" + path,
                data=json.dumps(data).encode() if data is not None else None,
                headers={"Content-Type": "application/json"},
                method=method,
            )
            with opener.open(request, timeout=20) as response:
                return json.load(response)["value"]

        options = {
            "binary": os.environ["TEST_CHROME"],
            "args": [
                "--headless",
                "--disable-background-networking",
                "--no-first-run",
                "--disable-sync",
                "--window-size=1360,1020",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
            ],
        }
        session = call(
            "/session",
            {
                "capabilities": {
                    "alwaysMatch": {
                        "browserName": "chrome",
                        "goog:chromeOptions": options,
                    }
                }
            },
        )
        prefix = "/session/" + session["sessionId"]
        try:
            yield lambda path, data: call(prefix + path, data)
        finally:
            call(prefix, method="DELETE")


@override_settings(
    DEBUG=False, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"
)
def test_owner_workspace_switches_without_retaining_previous_business():
    fixture = sales.prepare()
    owner = fixture["owner"]
    org = fixture["org"]
    email = owner.get("/api/v1/auth/me/").json()["email"]
    assert (
        command(
            owner, f"/api/v1/organizations/{org}/accounting/", "enable/", {}
        ).status_code
        == 201
    )
    tender = [{"method": "cash", "amount": "50000.00"}]
    assert (
        sales.complete(fixture, sales.confirmed_sale(fixture, 2), tender).status_code
        == 201
    )
    procurement.configure_supplier(fixture)
    order = procurement.placed_order(fixture, 5)
    other = auth.create_business(owner)
    url = sales.sales_url(other)
    customer = command(
        owner,
        url,
        "customers/create/",
        {"display_name": "Zawadi", "external_reference": "SHOP-95"},
    ).json()["customer_id"]
    command(owner, url, "customers/create/", {"display_name": "Another buyer"})

    with (
        make_server(
            "127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHandler
        ) as server,
        browser() as call,
    ):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def js(code, *args):
            return call("/execute/sync", {"script": code, "args": args})

        def wait_for(expression):
            for _ in range(80):
                if js(f"return !!({expression})"):
                    return
                time.sleep(0.1)
            details = js(
                "return ['task-error','task-note','outcome'].map(id=>document.getElementById(id).textContent)"
            )
            pytest.fail(f"Timed out waiting for {expression} {details}")

        def select_org(value):
            js(
                "const s=document.getElementById('business');s.value=arguments[0];s.dispatchEvent(new Event('change'))",
                value,
            )

        def open_form(task):
            js("document.querySelector('[data-task='+arguments[0]+']').click()", task)
            wait_for(
                "document.getElementById('retail').open && !document.getElementById('task-form').hidden"
            )
            assert js(
                "return document.getElementById('retail').scrollWidth <= document.getElementById('retail').clientWidth"
            )

        def fields(**values):
            js(
                """
                const controls=document.getElementById('task-form').elements;
                for (const [name,value] of Object.entries(arguments[0])) {
                    const node=controls.namedItem(name);
                    node.value=value;
                    node.dispatchEvent(new Event('change'));
                }
            """,
                values,
            )

        def save(text):
            assert js(
                "const f=document.getElementById('task-form'); if(!f.reportValidity())return false; f.requestSubmit();return true"
            )
            wait_for(
                f"document.getElementById('outcome').textContent.includes('{text}')"
            )

        try:
            call("/url", {"url": f"http://127.0.0.1:{server.server_port}/"})
            wait_for("!document.getElementById('welcome').hidden")
            js(
                "const f=document.getElementById('login');f.email.value=arguments[0];f.password.value=arguments[1];f.requestSubmit()",
                email,
                auth.PASSWORD,
            )
            wait_for("!document.getElementById('workspace').hidden")
            select_org(org)
            wait_for(
                "document.getElementById('grid').textContent.includes('Fragrance')"
            )
            js("document.getElementById('explain-profit').click()")
            wait_for("document.querySelector('#day-review details')")
            js("document.querySelector('#day-review summary').click()")
            assert js(
                "return document.querySelector('#day-review details').textContent.includes('S-000000000001')"
            )
            assert js(
                "return document.querySelector('#day-review dd').textContent.includes('50,000')"
            )
            assert js(
                "return document.querySelector('#day-review details').textContent.includes('-25,600')"
            )
            js("document.getElementById('explain-profit').click()")
            js("document.querySelector('[data-view=insights]').click()")
            wait_for(
                "document.getElementById('evidence').textContent.includes('too little')"
            )
            js("document.querySelector('[data-view=accounts]').click()")
            wait_for("document.getElementById('grid').textContent.includes('CASH')")
            js(
                "document.querySelector('[data-view=lookup]').click();const f=document.getElementById('lookup');f.query.value='Fragrance';f.language.value='sw';f.requestSubmit()"
            )
            wait_for("document.getElementById('answer').textContent.includes('Bei')")
            call(
                "/goog/cdp/execute",
                {
                    "cmd": "Emulation.setDeviceMetricsOverride",
                    "params": {
                        "width": 375,
                        "height": 900,
                        "deviceScaleFactor": 1,
                        "mobile": True,
                    },
                },
            )
            js("document.querySelector('[data-view=stock]').click()")
            assert js("return document.documentElement.scrollWidth===375")
            open_form("supplier-receipts")
            fields(purchase_order_id=order)
            wait_for("document.querySelector('#order-lines input')")
            fields(delivery_reference="GRN-BROWSER")
            js("""
                document.querySelector('#order-lines input').value='2';
                document.getElementById('add-expense').click();
                const [cost,description]=document.querySelectorAll('#expenses input');
                cost.value='200';
                description.value='Delivery';
                const realFetch=window.fetch;
                window.fetch=async (...args) => {
                    const response=await realFetch(...args);
                    if(args[0].includes('/retail/supplier-') && response.status===201)
                        throw new TypeError('Simulated network loss');
                    return response;
                };
                document.getElementById('task-form').requestSubmit();
            """)
            wait_for("!document.getElementById('recovery').hidden")
            js("document.getElementById('check-result').click()")
            wait_for(
                "document.getElementById('outcome').textContent.includes('Delivery received')"
            )
            open_form("supplier-receipts")
            fields(purchase_order_id=order)
            wait_for("document.querySelector('#order-lines [data-remaining]')")
            assert (
                Decimal(
                    js(
                        "return document.querySelector('#order-lines [data-remaining]').dataset.remaining"
                    )
                )
                == 3
            )
            js("document.getElementById('dismiss').click()")
            receipt = procurement.read(fixture, "receipts", order)[0]["id"]

            def open_bill(expected):
                open_form("payables")
                fields(bill_receipt=receipt)
                wait_for(
                    f"document.getElementById('bill-review').textContent.includes('{expected}')"
                )
                assert js(
                    "const d=document.getElementById('retail');return d.scrollWidth<=d.clientWidth"
                )

            def recover_bill(kind):
                js("""
                    const form=document.getElementById('task-form');
                    form.elements.bill_confirmed.checked=true;
                    form.requestSubmit();
                """)
                wait_for("!document.getElementById('recovery').hidden")
                assert not js(
                    "return JSON.stringify(localStorage).includes('BROWSER-')"
                )
                js("document.getElementById('check-result').click()")
                wait_for(
                    f"document.getElementById('outcome').textContent.includes('{kind} recorded')"
                )

            open_bill("Expected invoice")
            fields(
                invoice_date=(date.today() - timedelta(days=1)).isoformat(),
                bill_reference="BROWSER-INV",
                bill_amount="24200",
            )
            assert js(
                "return document.getElementById('bill-preview').textContent.includes('must match')"
            )
            fields(bill_amount="24000")
            recover_bill("Invoice")
            open_bill("BROWSER-INV")
            fields(bill_method="mobile_money")
            fields(bill_reference="BROWSER-PAY", bill_amount="24000")
            recover_bill("Payment")
            assert len(procurement.read(fixture, "payments", order)) == 1
            line = procurement.read(fixture, "receipts/lines", order)[0]
            assert (
                procurement.command(
                    fixture,
                    "returns/create/",
                    {
                        "purchase_order_id": order,
                        "receipt_line_id": line["id"],
                        "quantity": "1",
                        "reason": "Damaged",
                    },
                ).status_code
                == 201
            )
            open_bill("Settled")
            fields(bill_reference="BROWSER-CN", bill_amount="12000")
            assert js(
                "return document.getElementById('bill-preview').textContent.includes('To recover')"
            )
            recover_bill("Credit")
            open_bill("Supplier owes us")
            js("""
                const statement=document.getElementById('statement-amount');
                statement.value='-12000';
                statement.dispatchEvent(new Event('input'));
            """)
            assert js(
                "return document.getElementById('bill-review').textContent.includes('Statement matches')"
            )
            js("""
                const statement=document.getElementById('statement-amount');
                statement.value='-11999.99';
                statement.dispatchEvent(new Event('input'));
            """)
            assert js(
                "return document.getElementById('bill-review').textContent.includes('0.01 higher')"
            )
            assert js(
                "return document.getElementById('save').hidden && document.getElementById('bill-review').textContent.includes('BROWSER-PAY')"
            )
            assert len(procurement.read(fixture, "credits", order)) == 1
            js("document.getElementById('dismiss').click()")
            select_org(other)
            wait_for(
                "document.getElementById('grid').textContent.includes('No active products')"
            )
            assert not js("return document.body.textContent.includes('Fragrance')")
            assert not js("return document.body.textContent.includes('BROWSER-INV')")
            open_form("warehouses")
            fields(code="FIRST", warehouse_name="Store")
            save("Warehouse added")
            open_form("products")
            fields(name="Coffee", sku="beans", price="1234.125")
            save("BEANS")
            open_form("receipts")
            fields(quantity="4", unit_cost="500", reason="Opening delivery")
            save("Stock received")
            open_form("checkout")
            fields(quantity="2")
            js("document.getElementById('add-line').click()")
            assert js(
                "return document.getElementById('total').textContent.includes('2,468.25')"
            )
            js("""
                document.getElementById('customers-search').value='shop-95';
                document.getElementById('customers-find').click();
            """)
            wait_for(
                "document.querySelector('[name=customer_id]').options.length===2 && document.getElementById('customers-status').textContent.includes('1 found')"
            )
            fields(customer_id=customer)
            fields(method="mobile_money")
            fields(external_reference="TEST-PAYMENT")
            js("""
                document.getElementById('split').click();
                const [mobile,cash]=document.querySelectorAll('#payments [name=amount]');
                mobile.value='2000';
                cash.value='468.24';
                cash.dispatchEvent(new Event('input'));
                const f=document.getElementById('task-form');
                f.elements.confirmed.checked=true;
                f.requestSubmit();
            """)
            wait_for(
                "document.getElementById('task-error').textContent.includes('match the sale total')"
            )
            assert js(
                "return document.getElementById('balance').textContent.includes('0.01')"
            )
            js("""
                const cash=document.querySelectorAll('#payments [name=amount]')[1];
                cash.value='468.25';
                cash.dispatchEvent(new Event('input'));
            """)
            assert not js(
                "return document.getElementById('task-form').elements.confirmed.checked"
            )
            assert js(
                "const d=document.getElementById('retail');return d.scrollWidth<=d.clientWidth"
            )
            # Lose the successful HTTP response after the real transaction commits.
            js("""
                const realFetch=window.fetch;
                window.fetch=async (...args) => {
                    const response=await realFetch(...args);
                    if(args[0].endsWith('/retail/checkout/') && response.status===201)
                        throw new TypeError('Simulated network loss');
                    return response;
                };
                const f=document.getElementById('task-form');
                f.elements.confirmed.checked=true;
                f.requestSubmit();
            """)
            wait_for("!document.getElementById('recovery').hidden")
            assert not js(
                "return JSON.stringify(localStorage).includes('TEST-PAYMENT')"
            )
            call("/refresh", {})
            wait_for("!document.getElementById('workspace').hidden")
            select_org(other)
            wait_for("!document.getElementById('resolve').hidden")
            js(
                "document.getElementById('resolve').click();document.getElementById('check-result').click()"
            )
            wait_for(
                "document.getElementById('outcome').textContent.includes('Sale S-')"
            )
            assert js(
                "return document.getElementById('grid').textContent.includes('2 EA')"
            )
            assert js(
                "return document.getElementById('outcome').textContent.includes('2 payments')"
            )
            (sale,) = sales.read({"owner": owner, "sales": url}, "transactions")
            assert sale["customer_id"] == customer
            payments = sales.read(
                {"owner": owner, "sales": url}, "payments", sale["id"]
            )
            assert len(payments) == 2
            assert {p["method"]: Decimal(p["amount"]) for p in payments} == {
                "cash": Decimal("468.25"),
                "mobile_money": Decimal("2000"),
            }

            # Drive each new commercial panel with the same 375 px browser.
            def choose(name, index=1):
                wait_for(
                    f"document.getElementById('op-{name}')?.options.length>{index}"
                )
                js(
                    """
                    const node=document.getElementById('op-'+arguments[0]);
                    node.selectedIndex=arguments[1];
                    node.dispatchEvent(new Event('change',{bubbles:true}));
                """,
                    name,
                    index,
                )

            def post_operation(expected):
                assert js(
                    "const d=document.getElementById('retail');return d.scrollWidth<=d.clientWidth"
                )
                js("document.getElementById('operation-confirm').click()")
                save(expected)

            def close_form():
                js("document.getElementById('dismiss').click()")

            open_form("purchasing")
            fields(**{"op-code": "SUP1", "op-name": "Coffee Farm"})
            js("""
                const original=window.fetch;
                window.fetch=async (...args)=>{
                    const response=await original(...args);
                    if(args[0].endsWith('/operations/supplier_create/') && response.status===201)
                        throw new TypeError('Simulated loss');
                    return response;
                };
                document.getElementById('operation-confirm').click();
                document.getElementById('task-form').requestSubmit();
            """)
            wait_for("!document.getElementById('recovery').hidden")
            js("document.getElementById('check-result').click()")
            wait_for(
                "document.getElementById('outcome').textContent.includes('Supplier added')"
            )
            open_form("purchasing")
            fields(operation="order_create")
            choose("suppliers")
            choose("warehouse")
            fields(**{"op-delivery": (date.today() + timedelta(days=3)).isoformat()})
            choose("variants")
            fields(**{"op-quantity": "4", "op-cost": "500"})
            js(
                "[...document.querySelectorAll('#operation-content button')].find(b=>b.textContent==='Add line').click()"
            )
            post_operation("Draft created")
            for step, outcome in [
                ("approve", "Order approved"),
                ("place", "Order marked as placed"),
            ]:
                open_form("purchasing")
                fields(operation="orders")
                choose("orders")
                wait_for("document.getElementById('op-decision')")
                fields(**{"op-decision": step})
                post_operation(outcome)
            open_form("supplier-receipts")
            fields(
                purchase_order_id=js(
                    "return document.querySelector('[name=purchase_order_id]').options[1].value"
                )
            )
            wait_for("document.querySelector('#order-lines input')")
            js("document.querySelector('#order-lines input').value='4'")
            fields(delivery_reference="REC-20")
            save("Delivery received")
            open_form("purchasing")
            fields(operation="purchase_return")
            choose("deliveries")
            fields(**{"op-quantity": "1", "op-reason": "Broken pack"})
            post_operation("Goods returned")
            open_form("inventory")
            choose("warehouse")
            choose("stock")
            fields(**{"op-quantity": "4", "op-reason": "Morning count"})
            wait_for(
                "document.getElementById('operation-content').textContent.includes('Variance -1')"
            )
            post_operation("Count recorded")
            open_form("customers")
            fields(**{"op-name": "Loyal buyer", "op-reference": "MEMBER-1"})
            js("document.getElementById('op-enrolled').click()")
            post_operation("Customer added")
            open_form("customers")
            fields(operation="customer_edit")
            wait_for(
                "document.getElementById('op-customers')?.textContent.includes('Member')"
            )
            close_form()
            open_form("team")
            fields(operation="branch_create")
            fields(**{"op-name": "East shop", "op-code": "EAST"})
            post_operation("Branch added")
            open_form("team")
            fields(operation="permissions")
            wait_for(
                "document.getElementById('operation-content').textContent.includes('sales')"
            )
            close_form()
            open_form("checkout")
            fields(customer_id=customer)
            js("""
                document.getElementById('add-line').click();
                document.querySelector('[name=on_account]').click();
                document.querySelector('[name=confirmed]').click();
            """)
            save("Payment due")
            open_form("invoices")
            fields(operation="receivables")
            choose("receivables")
            wait_for("document.getElementById('op-invoice-action')")
            fields(**{"op-invoice-action": "payment"})
            fields(**{"op-amount": "1234.13"})
            post_operation("Payment recorded")
            open_form("invoices")
            choose("sales")
            wait_for("document.getElementById('op-invoice-action')")
            fields(**{"op-invoice-action": "return"})
            fields(**{"op-quantity": "1", "op-reason": "Defective"})
            post_operation("Return recorded")
            open_form("invoices")
            fields(operation="refunds")
            choose("refunds")
            wait_for("document.getElementById('op-invoice-action')")
            fields(**{"op-invoice-action": "refund"})
            fields(**{"op-amount": "1234.13", "op-reason": "Defective"})
            post_operation("Refund recorded")
            open_form("checkout")
            fields(customer_id=customer)
            js("""
                document.getElementById('add-line').click();
                document.querySelector('[name=partial]').click();
                const amount=document.querySelector('#payments input');
                amount.value='500';
                amount.dispatchEvent(new Event('input'));
                document.querySelector('[name=confirmed]').click();
            """)
            assert js(
                "return document.getElementById('balance').textContent.includes('734.13')"
            )
            save("Still due TZS 734.13")
            select_org(org)
            wait_for(
                "document.getElementById('grid').textContent.includes('Fragrance')"
            )
            open_form("reports")
            wait_for(
                "document.getElementById('operation-content').textContent.includes('Ledger balances agree')"
            )
            fields(operation="journals")
            wait_for("document.querySelector('#operation-content details')")
            close_form()
            open_form("team")
            wait_for("document.getElementById('op-email')")
            invited = f"employee-{uuid4().hex}@example.invalid"
            fields(**{"op-email": invited, "op-role": "admin", "op-scope": "all"})
            post_operation("Invitation created")
            messages = [m for m in mail.outbox if m.to == [invited]]
            assert len(messages) == 2
            js("document.getElementById('logout').click()")
            wait_for("!document.getElementById('welcome').hidden")
            js(
                """
                document.getElementById('start-activation').click();
                const form=document.getElementById('access-form');
                form.elements.token.value=arguments[0];
                form.elements.password.value=arguments[1];
                form.requestSubmit();
            """,
                auth.extract_token(messages[0]),
                auth.PASSWORD,
            )
            wait_for(
                "document.getElementById('notice').textContent.includes('Account activated')"
            )
            js(
                "const f=document.getElementById('login');f.email.value=arguments[0];f.password.value=arguments[1];f.requestSubmit()",
                invited,
                auth.PASSWORD,
            )
            wait_for("!document.getElementById('session').hidden")
            js(
                """
                document.getElementById('join-business').click();
                const form=document.getElementById('access-form');
                form.elements.token.value=arguments[0];
                form.requestSubmit();
            """,
                auth.extract_token(messages[1]),
            )
            wait_for(
                "document.getElementById('access-help').textContent.includes('Administrator')"
            )
            assert js(
                "return document.getElementById('access-help').textContent.includes('All branches')"
            )
            assert js(
                "return !document.getElementById('access-form').elements.token.value"
            )
            assert not js("return document.getElementById('business').value")
            js("document.getElementById('access-submit').click()")
            wait_for(
                "document.getElementById('notice').textContent.includes('Invitation accepted')"
            )
            assert js("return document.getElementById('business').value") == str(org)
            assert js(
                "return document.getElementById('access-form').elements.token.value===''"
            )
            js("document.getElementById('logout').click()")
            wait_for("!document.getElementById('welcome').hidden")
        finally:
            server.shutdown()
            thread.join(timeout=5)


def test_browser_authenticator_enrollment_and_recovery():
    import re

    import pyotp
    from cryptography.fernet import Fernet
    from django.utils import timezone

    _, _, email = auth.create_actor()
    with (
        override_settings(
            DEBUG=False,
            AUTH_FACTOR_REQUIRED=True,
            AUTH_FACTOR_KEY=Fernet.generate_key().decode(),
            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
        ),
        make_server(
            "127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHandler
        ) as server,
        browser() as call,
    ):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def js(code, *args):
            return call("/execute/sync", {"script": code, "args": args})

        def wait(expression):
            for _ in range(100):
                if js("return !!(" + expression + ")"):
                    return
                time.sleep(0.1)
            pytest.fail("Could not complete authenticator step")

        def sign_in():
            wait("!document.getElementById('welcome').hidden")
            js(
                """
                const f=document.getElementById('login');
                f.elements.email.value=arguments[0];
                f.elements.password.value=arguments[1];
                f.requestSubmit();
            """,
                email,
                auth.PASSWORD,
            )
            wait("document.getElementById('factor').open")
            assert js("return document.getElementById('workspace').hidden")

        try:
            call("/url", {"url": f"http://127.0.0.1:{server.server_port}/?lang=sw"})
            sign_in()
            key = js("return document.getElementById('setup-key').textContent")
            token = re.findall(r"(?m)^[a-f0-9]{16}$", mail.outbox[-1].body)[0]
            js(
                """
                const f=document.getElementById('factor-form');
                f.elements.email_code.value=arguments[0];
                f.elements.code.value=arguments[1];
                f.requestSubmit();
            """,
                token,
                pyotp.TOTP(key).now(),
            )
            wait("document.querySelectorAll('#factor-codes li').length===10")
            recovery = js(
                "return document.querySelector('#factor-codes li').textContent"
            )
            js("document.getElementById('factor-done').click()")
            wait("!document.getElementById('onboard').hidden")
            js(
                """
                const form=document.getElementById("onboard");
                form.elements.display_name.value="Synthetic Mbeya";
                form.elements.slug.value=arguments[0];
                form.elements.branch_name.value="Main shop";
                form.elements.branch_name.dispatchEvent(new Event("input",{bubbles:true}));
                document.getElementById("shop-confirm").click();
                const real=window.fetch;
                window.requestsSent=0;
                window.fetch=async (...args)=>{
                    const response=await real(...args);
                    if(String(args[0]).endsWith("/organizations/onboard/")){
                        window.requestsSent++;
                        if(response.status===201) throw new TypeError("Interrupted registration");
                    }
                    return response;
                };
                form.requestSubmit();
            """,
                "mbeya-" + uuid4().hex,
            )
            wait(
                "window.requestsSent===1 && !document.querySelector('#onboard button').disabled"
            )
            assert js(
                "return document.getElementById('shop-review').textContent.includes('TZS')"
            )
            js("document.getElementById('onboard').requestSubmit()")
            wait("!document.getElementById('workspace').hidden")
            assert js(
                "return window.requestsSent===1 && document.getElementById('business').length===1"
            )
            assert js("return !document.querySelector('#factor-codes li')")
            js("document.getElementById('logout').click()")
            sign_in()
            js(
                """
                const f=document.getElementById('factor-form');
                f.elements.code.value=arguments[0];
                f.requestSubmit();
            """,
                recovery,
            )
            wait("!document.getElementById('workspace').hidden")
            assert js("return !document.getElementById('setup-key').textContent")
            with override_settings(AUTH_FACTOR_FRESH_SECONDS=2):
                time.sleep(2.1)
                js("""document.querySelector('[data-task="warehouses"]').click()""")
                wait("!document.getElementById('task-form').hidden")
                js("""
                    const f=document.getElementById("task-form");
                    f.elements.warehouse_name.value="Test shop";
                    f.elements.code.value="STEP";
                    f.requestSubmit();
                """)
                wait("document.getElementById('step-up').open")
                js("document.getElementById('step-up-cancel').click()")
                wait("!document.getElementById('save').disabled")
                assert (
                    js(
                        "return document.getElementById('task-form').elements.code.value"
                    )
                    == "STEP"
                )
                js("document.getElementById('task-form').requestSubmit()")
                wait("document.getElementById('step-up').open")
                js(
                    """
                    const f=document.getElementById("step-up-form");
                    f.elements.code.value=arguments[0];
                    f.requestSubmit();
                """,
                    pyotp.TOTP(key).at(timezone.now() + timedelta(seconds=30)),
                )
                wait(
                    "document.getElementById('outcome').textContent.includes('Warehouse added')"
                )
                assert js(
                    "return !document.getElementById('step-up-form').elements.code.value"
                )
        finally:
            server.shutdown()
            thread.join(timeout=5)
