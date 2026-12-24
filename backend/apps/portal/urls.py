from pathlib import Path

from django.http import FileResponse
from django.urls import path
from django.views.decorators.http import require_safe

PUBLIC = Path(__file__).with_name("public")


@require_safe
def asset(request, filename, shop=None):
    # Only literal routes below can select files. No tenant data in the shell.
    response = FileResponse((PUBLIC / filename).open("rb"))
    response["Cache-Control"] = "no-cache"
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    response["Referrer-Policy"] = "same-origin"
    return response


urlpatterns = [
    path("store/<slug:shop>/", asset, {"filename": "shop.html"}),
    path("workspace/language.js", asset, {"filename": "language.js"}),
    path("workspace/shop.js", asset, {"filename": "shop.js"}),
    path("", asset, {"filename": "index.html"}, name="workspace"),
    path("workspace/app.css", asset, {"filename": "app.css"}),
    path("workspace/app.js", asset, {"filename": "app.js"}),
    path("workspace/retail.js", asset, {"filename": "retail.js"}),
    path("workspace/operations.js", asset, {"filename": "operations.js"}),
    path("workspace/payables.js", asset, {"filename": "payables.js"}),
]
