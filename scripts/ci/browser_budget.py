"""Enforce the initial JS transfer budget independently for each Django shell."""

import gzip
from html.parser import HTMLParser
from pathlib import Path

PUBLIC = Path(__file__).resolve().parents[2] / "backend/apps/portal/public"


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.size = 0

    def handle_starttag(self, tag, attrs):
        if tag != "script":
            return
        src = dict(attrs).get("src") or ""
        path = PUBLIC / Path(src).name
        if src != f"/workspace/{path.name}" or path.suffix != ".js":
            raise ValueError("Unexpected script source")
        self.size += len(gzip.compress(path.read_bytes(), compresslevel=6))


for shell in ("index.html", "shop.html"):
    scripts = Scripts()
    scripts.feed((PUBLIC / shell).read_text(encoding="utf-8"))
    print(f"{shell} initial scripts: {scripts.size} gzip bytes")
    if not 0 < scripts.size <= 150_000:
        raise SystemExit("Check initial JavaScript budget")
