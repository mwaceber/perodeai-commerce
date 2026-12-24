# Backend container and CI

Run `python3 scripts/ci/scan_secrets.py` from the repository root **after staging**
and again after any change to the index. The script checks the entire Git index
and rejects private paths before exporting a temporary snapshot. It runs Gitleaks
with default rules plus a project credential rule. It does not scan untracked
files, unstaged content or history. Never display a matching value in logs.
Treat any credential previously committed as exposed and rotate it wherever used.

The scanner uses Python 3, Git and `dpkg-deb` on Linux amd64. For offline use,
set `GITLEAKS_DEB` to a local copy of the Ubuntu package
`gitleaks_8.16.0-1build2_amd64.deb`. The same SHA-256 is checked on both paths.

Build from the repository root with `docker build -t perodeai-backend:local backend`.
The runtime uses locked Python dependencies, production Django settings, a
non-root UID and a single Gunicorn worker by default. CI imports the WSGI app with
a read-only root filesystem, writable temporary memory and networking disabled.
It runs database tests separately with disposable masked credentials on a
GitHub-hosted runner. No live mail, database or proxy path is tested by the
image check.

Before staging, supply runtime settings from a secret manager, including a
dedicated Django signing key, a separate [factor encryption key](authenticator.md), explicit allowed hosts, the restricted app database
credentials and SMTP configuration. Mount the database CA bundle read-only
at the path configured by `DB_SSLROOTCERT`. Keep port 8000 private behind a
TLS proxy. Configure Gunicorn's trusted forwarding addresses to include only
that proxy and have it replace forwarded scheme headers with the actual scheme.
Verify HTTPS redirects, session cookies, readiness, TLS hostname validation,
mail and logs in staging. The application image does not run migrations at
startup. Use a separate migration identity and a reviewed migration plan.

Record the deployed digest. For an application rollback, check that the previous
image understands the current schema, redeploy its digest, then verify readiness
and reconciliation. If incompatible, pause writes and review a forward fix.
Never automatically reverse a financial migration or remove a data volume.

## Local release rehearsal

From the repository root with Docker, OpenSSL, the locked backend venv, Chrome
for Testing and the corresponding ChromeDriver installed, export TEST_CHROME
and TEST_CHROMEDRIVER as absolute paths. Run the following against a local
Docker daemon. The optional matrix requires Playwright with Chromium, Firefox
and WebKit installed. Use the pinned test package with Node 22.

```bash
npm ci --prefix backend/browser --ignore-scripts --no-fund --no-audit
node backend/browser/node_modules/playwright/cli.js install --only-shell chromium firefox webkit
RUN_PLAYWRIGHT=1 bash scripts/ci/verify_local.sh
python3 scripts/ci/browser_budget.py
```

The script assigns random loopback ports, creates its own empty PostgreSQL 16
containers with temporary data storage, sets the CI flags only for these
fixtures, runs the migration rollback and reapply check, compares OpenAPI,
runs SQL checks twice and verifies a separate logical restore. It stops its own
containers on exit. Keep the private JUnit directory local. Check the test count,
zero skips and all six browser/language results before recording a pass.
The optional pytest arguments select focused tests only. A focused run is
insufficient for release. A host reboot can discard the temporary artifacts.

### Accessibility evidence

The browser matrix runs the pinned test-only axe-core package on login, workspace, an open SKU review, checkout, cart and order tracking. Inspect all 36 `Accessibility` records in `browsers.log` for both languages and all engines. Any reported violation fails the run. Investigate each incomplete rule in `review`. For solid workspace table text, cross-check the measured foreground and ancestor background ratio logged by the test. Other text, overlays and controls need separate review.

The matrix doubles the root font at 320 CSS pixels with reduced motion and checks viewport overflow and control bounds. Scrollable table content is intentionally wider than the viewport. On supported devices also check native zoom, keyboard order and visible focus, screen reader announcements and error recovery, including after losing connectivity. Record browser, OS, assistive technology, language, reproduction steps and outcome. Automated results alone cannot establish WCAG conformance.

## Transport rollout

The application checks the day, inventory, counter, tracking, invitation and authentication SQL functions for readiness. Apply migrations
before replacing instances. Block staging egress to payment hosts and set
DEPLOYMENT_ENV=staging and CLICKPESA_ENABLED=0. Use verified TLS to PostgreSQL
also for migrations by setting DB_SSLMODE=verify-full and DB_SSLROOTCERT.
Check the edge sends only trusted forwarding headers and enforces HTTPS for all
routes and assets. Validate automatic certificate renewal and alert delivery.
After verification, rehearse DJANGO_HSTS_SECONDS=3600 on the staging HTTPS
hostname and inspect the response header. Increase only after review, up to
31536000. No preload or subdomain inclusion. The default zero deliberately
leaves Django security.W004 visible. A previously stored browser policy can
remain in effect until expiry. See [Django SecurityMiddleware](https://docs.djangoproject.com/en/5.2/ref/middleware/#http-strict-transport-security).
