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
dedicated Django signing key, explicit allowed hosts, the restricted app database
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
