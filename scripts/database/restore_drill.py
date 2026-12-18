#!/usr/bin/env python3
"""Stream a synthetic PostgreSQL fixture into a new private verification cluster."""

import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from time import monotonic

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
DATABASE = "perodeai_commerce"
ADMIN = "perodeai_admin"
READ_ONLY = (
    "-c default_transaction_read_only=on -c lock_timeout=2s -c statement_timeout=30s"
)


def require(condition, message):
    if not condition:
        sys.exit(message)


def fixture_source():
    host = os.getenv("PGHOST", "")
    port = os.getenv("PGPORT", "")
    require(
        os.getenv("PERODEAI_SYNTHETIC_FIXTURES") == "1"
        and re.fullmatch("/tmp/perode-pg(-[a-z0-9]+)?", host)
        and port.isdecimal()
        and 1024 <= int(port) <= 65535
        and os.getenv("PGDATABASE") == DATABASE
        and os.getenv("PGUSER") == ADMIN,
        "Refusing any source except an explicitly identified isolated fixture.",
    )
    path = Path(host)
    require(
        path.resolve() == path
        and path.stat().st_uid == os.getuid()
        and path.stat().st_mode & 0o077 == 0
        and (path / f".s.PGSQL.{port}").is_socket(),
        "Source requires a private, owned socket directory.",
    )
    # Prevent inherited libpq overrides such as PGHOSTADDR and PGSERVICE.
    for key in list(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    return path, port


def fingerprint(db):
    db.execute("SET LOCAL TIME ZONE 'UTC'")
    result = {}
    for schema, name in db.execute("""
        SELECT schemaname, tablename FROM pg_tables
        WHERE schemaname !~ '^pg_' AND schemaname <> 'information_schema'
        ORDER BY 1, 2
    """):
        query = sql.SQL("""
            SELECT count(*), sha256(string_agg(digest,''::bytea ORDER BY digest))
            FROM (SELECT sha256(convert_to(to_jsonb(t)::text, 'UTF8')) digest
                  FROM {} t) rows
        """).format(sql.Identifier(schema, name))
        result[schema, name] = db.execute(query).fetchone()
    return result


def stream(source, reader, target, writer):
    # No role passwords, dump files, or database contents in process output.
    with subprocess.Popen(
        reader, env=source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as producer:
        try:
            subprocess.run(
                writer,
                env=target,
                stdin=producer.stdout,
                timeout=90,
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            producer.stdout.close()
        require(producer.wait() == 0, f"{reader[0]} failed.")


@contextmanager
def private_target(server, common, port):
    # Match the bootstrap grantor so role memberships keep their ADMIN semantics.
    dest = Path(tempfile.mkdtemp(dir="/tmp", prefix="perode-restore-"))
    print(f"Private target retained at {dest}", flush=True)
    target = dict(common, PGHOST=str(dest), PGUSER=ADMIN, PGDATABASE="postgres")
    data = dest / "data"
    ctl = [server / "pg_ctl", "-D", data, "-w"]
    silent = {"env": target, "stdout": subprocess.DEVNULL}
    subprocess.run(
        [
            server / "initdb",
            "-D",
            data,
            "-U",
            ADMIN,
            "--auth-local=trust",
            "--auth-host=reject",
            "--no-locale",
            "-E",
            "UTF8",
        ],
        check=True,
        **silent,
    )
    subprocess.run(
        [
            *ctl,
            "-l",
            dest / "server.log",
            "-o",
            f"-c listen_addresses='' -k {dest} -p {port} -c unix_socket_permissions=0700",
            "start",
        ],
        check=True,
        **silent,
    )
    try:
        yield dest, target
    finally:
        subprocess.run([*ctl, "-m", "fast", "stop"], check=True, **silent)


def restore_roles(clients, source, target, psql):
    roles = subprocess.check_output(
        [
            clients / "pg_dumpall",
            "-w",
            "-l",
            DATABASE,
            "--roles-only",
            "--no-role-passwords",
        ],
        env=source,
        stderr=subprocess.DEVNULL,
    )
    # initdb already created the bootstrap role. Keep ALTERs and all grants.
    bootstrap = f"CREATE ROLE {ADMIN};\n".encode()
    require(roles.count(bootstrap) == 1, "Unexpected fixture bootstrap role.")
    subprocess.run(
        psql,
        input=roles.replace(bootstrap, b"", 1),
        stderr=subprocess.DEVNULL,
        check=True,
        env=target,
        stdout=subprocess.DEVNULL,
    )


def drill():
    started = monotonic()
    os.umask(0o077)
    host, port = fixture_source()
    common = {"PATH": "/usr/bin:/bin", "PGPORT": port, "PGCONNECT_TIMEOUT": "5"}
    source = dict(
        common,
        PGHOST=str(host),
        PGUSER=ADMIN,
        PGDATABASE=DATABASE,
        PGOPTIONS=READ_ONLY,
    )
    with psycopg.connect(
        host=str(host),
        port=port,
        user=ADMIN,
        dbname=DATABASE,
        connect_timeout=5,
        options=READ_ONLY,
    ) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        require(
            db.execute("SHOW data_directory").fetchone()[0] == str(host / "data")
            and db.execute("SHOW listen_addresses").fetchone()[0] == ""
            and db.execute("""
                SELECT count(*) FROM tenancy.organizations WHERE id IN
                    ('20000000-0000-4000-8000-000000000011',
                     '20000000-0000-4000-8000-000000000012')
            """).fetchone()[0]
            == 2,
            "Fixture cluster or CI tenant identity check failed.",
        )
        major = db.info.server_version // 10000
        clients = Path(f"/usr/lib/postgresql/{major}/bin")
        server = host / clients.relative_to("/")
        if not (server / "initdb").is_file():
            server = clients
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        before = fingerprint(db)
        require(
            before.get(("commerce_finance", "journals"), (0,))[0] > 0,
            "Run accounting integration tests before the drill.",
        )

        with private_target(server, common, port) as (dest, target):
            psql = [clients / "psql", "-X", "-w", "-q", "-v", "ON_ERROR_STOP=1"]
            restore_roles(clients, source, target, psql)
            stream(
                source,
                [
                    clients / "pg_dump",
                    "-w",
                    "-Fc",
                    "--lock-wait-timeout=2s",
                    "--snapshot",
                    snapshot,
                    DATABASE,
                ],
                target,
                [
                    clients / "pg_restore",
                    "-w",
                    "--exit-on-error",
                    "--create",
                    "--dbname=postgres",
                ],
            )
            db.rollback()  # Release source locks as soon as the stream is complete.
            with psycopg.connect(
                host=str(dest),
                port=port,
                user=ADMIN,
                dbname=DATABASE,
                connect_timeout=5,
                options=READ_ONLY,
            ) as restored:
                require(before == fingerprint(restored), "Restore data mismatch.")
                checks = Path(__file__).with_name("restore_checks.sql")
                restored.execute(checks.read_text())
            subprocess.run(
                [
                    *psql,
                    "-d",
                    DATABASE,
                    "-f",
                    ROOT / "tests/security/database/test_foundation.sql",
                ],
                stderr=subprocess.DEVNULL,
                check=True,
                env=target,
                stdout=subprocess.DEVNULL,
            )
    journals = before["commerce_finance", "journals"][0]
    print(
        f"Verified {len(before)} tables, {journals} journals, role grants and "
        f"commercial reconciliation in {monotonic() - started:.1f}s. Target stopped."
    )


if __name__ == "__main__":
    try:
        drill()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Isolated restore failed during {Path(exc.cmd[0]).name}.")
    except psycopg.Error as exc:
        sys.exit(f"Database check failed ({exc.sqlstate or 'connection error'}).")
