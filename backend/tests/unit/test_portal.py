from django.test import Client


def test_workspace_assets_are_public_but_contain_no_session_data():
    client = Client()
    for path, content_type in (
        ("/", "text/html"),
        ("/workspace/app.css", "text/css"),
        ("/workspace/app.js", "javascript"),
        ("/workspace/retail.js", "javascript"),
        ("/workspace/language.js", "javascript"),
        ("/workspace/shop.js", "javascript"),
        ("/store/example/", "text/html"),
        ("/workspace/operations.js", "javascript"),
        ("/workspace/payables.js", "javascript"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert content_type in response["Content-Type"]
        assert "script-src 'self'" in response["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in response["Content-Security-Policy"]
        assert response["Referrer-Policy"] == "same-origin"
        assert not response.cookies
        response.close()
    assert client.get("/workspace/urls.py").status_code == 404
    assert client.post("/").status_code == 405


def test_api_denial_disables_caching_and_sensor_access():
    response = Client(enforce_csrf_checks=True).post(
        "/api/v1/stores/example/order/", data={}, content_type="application/json"
    )
    assert response.status_code == 403
    assert response["Cache-Control"] == "no-store"
    assert response["Cross-Origin-Resource-Policy"] == "same-origin"
    assert "geolocation=()" in response["Permissions-Policy"]
