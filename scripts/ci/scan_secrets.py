#!/usr/bin/env python3
"""Scan the complete Git index with a pinned scanner, including during local review."""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = (
    "https://archive.ubuntu.com/ubuntu/pool/universe/g/gitleaks/"
    "gitleaks_8.16.0-1build2_amd64.deb"
)
DIGEST = "69f0cda90c1ead788bcb64fd7c6f6bc316720ff30c3f8edcf64d41436a0669a0"
PRIVATE = re.compile(
    r"(^|/)(?:\.env(?!.*\.example$)(?:\..*)?|\.aws/.*|(?:perodeai-)?backups/.*"
    r"|.*\.(?:pem|key|dump|backup|pgdump|sql\.(?:gz|xz|zst)))$",
    re.IGNORECASE,
)


def scan(temp):
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    if not files or any(
        PRIVATE.search(os.fsdecode(name)) for name in files.split(b"\0")
    ):
        sys.exit("Empty index or private file in the index. Check git status.")

    package = temp / "scanner.deb"
    if "GITLEAKS_DEB" in os.environ:
        package = Path(os.environ["GITLEAKS_DEB"])
    else:
        with urllib.request.urlopen(PACKAGE, timeout=30) as response:
            package.write_bytes(response.read())
    if hashlib.sha256(package.read_bytes()).hexdigest() != DIGEST:
        sys.exit("Gitleaks package failed checksum verification.")
    subprocess.run(["dpkg-deb", "-x", package, temp / "scanner"], check=True)
    tree = temp / "index"
    tree.mkdir()
    subprocess.run(
        ["git", "checkout-index", "--all", f"--prefix={tree}/"], cwd=ROOT, check=True
    )
    report = temp / "findings.json"
    result = subprocess.run(
        [
            temp / "scanner/usr/bin/gitleaks",
            "detect",
            "--no-git",
            "--no-banner",
            "--redact",
            "--source",
            tree,
            "--config",
            tree / "scripts/ci/gitleaks.toml",
            "--report-path",
            report,
        ],
        cwd=temp,
        check=False,
    )
    if result.returncode and report.is_file():
        for item in json.loads(report.read_text()):
            print(item["RuleID"], item["File"], item["StartLine"])
    result.check_returncode()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        scan(Path(directory))
