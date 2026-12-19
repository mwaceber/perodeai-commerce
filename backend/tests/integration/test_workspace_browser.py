"""Opt-in loopback smoke test against disposable CI data and matching local Chrome binaries."""

import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from urllib.request import ProxyHandler, Request, build_opener
from wsgiref.simple_server import WSGIRequestHandler, make_server

import pytest
from django.core.wsgi import get_wsgi_application
from django.test import override_settings

from tests.integration import test_business_management as auth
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


@contextmanager
def browser():
    # No external package or shared profile. Let ChromeDriver select a free port.
    driver = subprocess.Popen(
        [os.environ["TEST_CHROMEDRIVER"], "--port=0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        for line in driver.stdout:
            if "started successfully on port" in line:
                port = int(line.split()[-1].rstrip("."))
                break
        else:
            pytest.fail("ChromeDriver did not start")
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
    finally:
        driver.terminate()
        driver.wait(timeout=5)


@override_settings(DEBUG=False)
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
    other = auth.create_business(owner)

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
            pytest.fail(f"Timed out waiting for {expression}")

        def select_org(value):
            js(
                "const s=document.getElementById('business');s.value=arguments[0];s.dispatchEvent(new Event('change'))",
                value,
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
            select_org(other)
            wait_for(
                "document.getElementById('grid').textContent.includes('No active products')"
            )
            assert not js("return document.body.textContent.includes('Fragrance')")
            js("document.getElementById('logout').click()")
            wait_for("!document.getElementById('welcome').hidden")
        finally:
            server.shutdown()
            thread.join(timeout=5)
