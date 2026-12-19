import json
import os
from decimal import Decimal
from uuid import UUID, uuid4

import psycopg
import pytest

from tests.integration.test_business_management import (
    accept_invitation,
    create_actor,
    create_business,
    invite_existing,
    new_client,
    write,
)
from tests.integration.test_integrity import compete, database_connection
from tests.integration.test_inventory import command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_ACCOUNTING_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]

POST = "journals/post/"
REVERSE = "journals/reverse/"
CREATE = "accounts/create/"
STATUS = "accounts/status/"


@pytest.fixture
def book():
    owner, actor, _ = create_actor()
    org = create_business(owner)
    base = f"/api/v1/organizations/{org}/accounting/"
    assert owner.get(base + "settings/").json() == []
    assert command(owner, base, "enable/", {}).status_code == 201
    return owner, actor, org, base


def journal(code="CASH", amount="1234.25"):
    return {
        "reference": "Opening capital",
        "posting_date": "2024-02-29",
        "currency": "TZS",
        "lines": [
            {"code": code, "debit": amount},
            {"code": "CAPITAL", "credit": amount},
        ],
    }


def test_owner_session_and_tenant_boundary(book):
    owner, _, org, base = book
    outsider, _, email = create_actor()
    other_org = create_business(outsider)
    other = f"/api/v1/organizations/{other_org}/accounting/"
    assert command(outsider, other, "enable/", {}).status_code == 201
    assert new_client().get(base + "accounts/").status_code == 403
    assert write(owner, base + POST, journal()).status_code == 400
    assert (
        owner.post(
            base + POST,
            journal(),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        ).status_code
        == 403
    )
    assert outsider.get(base + "journals/").status_code == 403
    assert command(outsider, base, POST, journal()).status_code == 403

    original = command(owner, base, POST, journal()).json()["id"]
    assert outsider.get(other + "journals/").json() == []
    reversal = {
        "journal_id": original,
        "reference": "Void",
        "posting_date": "2024-03-01",
    }
    assert command(outsider, other, REVERSE, reversal).status_code == 400
    _, token = invite_existing(owner, org, email, role="staff")
    assert accept_invitation(outsider, token).status_code == 201
    assert outsider.get(base + "trial-balance/").status_code == 403
    assert command(outsider, base, REVERSE, reversal).status_code == 403


def test_concurrent_retry_is_auditable_and_conflicting_payload_is_rejected(book):
    owner, actor, _, base = book
    key = str(uuid4())

    def submit(client):
        return command(client, base, POST, journal(), key)

    assert sorted(compete(owner, [submit, submit])) == [200, 201]
    assert command(owner, base, POST, journal(amount="2000"), key).status_code == 409
    (entry,) = owner.get(base + "journals/").json()
    assert submit(owner).json() == {"id": entry["id"], "replayed": True}
    assert entry["actor_id"] == actor and entry["source_id"] == key
    assert UUID(entry["request_id"])
    assert entry["source"] == "post"


def test_failed_post_rolls_back_header_lines_and_idempotency_key(book):
    owner, _, _, base = book
    key = str(uuid4())
    unbalanced = journal()
    unbalanced["lines"][1]["credit"] = "1234.24"
    both = journal()
    both["lines"][0]["credit"] = "1"
    for payload in (
        unbalanced,
        both,
        journal("UNKNOWN"),
        journal("CAPITAL"),
        journal(amount="0.0000001"),
        {**journal(), "currency": "USD"},
        {**journal(), "posting_date": "9999-12-31"},
    ):
        assert command(owner, base, POST, payload, key).status_code == 400
    assert owner.get(base + "journals/").json() == []
    totals = owner.get(base + "trial-balance/").json()
    assert {"CASH", "CAPITAL"} <= {row["code"] for row in totals}
    assert all(Decimal(r["credit"]) == Decimal(r["debit"]) == 0 for r in totals)

    amount = "999999999999999999999999.123456"
    raw = json.dumps(journal(amount=amount)).replace(f'"{amount}"', amount)
    response = command(owner, base, POST, raw, key)
    assert response.status_code == 201
    (entry,) = owner.get(base + "journals/").json()
    assert entry["lines"][0]["debit"] == entry["lines"][1]["credit"] == amount
    assert UUID(entry["request_id"]) == UUID(response.headers["X-Request-ID"])


def test_account_hierarchy_closed_month_and_reversal_history(book):
    owner, _, _, base = book
    account = {"code": "TILL", "name": "Till", "classification": "asset"}
    for parent in ("MISSING", "CAPITAL"):
        invalid = {**account, "parent_code": parent}
        assert command(owner, base, CREATE, invalid).status_code == 400
    assert command(owner, base, CREATE, account).status_code == 201
    assert command(owner, base, CREATE, account).status_code == 409
    child = {**account, "code": "TILL.1", "parent_code": "TILL"}
    assert command(owner, base, CREATE, child).status_code == 201
    inactive = {"code": "TILL", "active": False}
    assert command(owner, base, STATUS, inactive).status_code == 400
    original = command(owner, base, POST, journal("TILL.1")).json()["id"]
    inactive["code"] = "TILL.1"
    assert command(owner, base, STATUS, inactive).status_code == 201
    assert command(owner, base, POST, journal("TILL.1")).status_code == 400

    cutoff = {"through": "2024-02-29"}
    assert command(owner, base, "periods/close/", cutoff).status_code == 201
    assert command(owner, base, POST, journal()).status_code == 400
    undo = {
        "journal_id": original,
        "posting_date": cutoff["through"],
        "reference": "Void",
    }
    assert command(owner, base, REVERSE, undo).status_code == 400
    undo["posting_date"] = "2024-03-01"
    assert command(owner, base, REVERSE, undo).status_code == 201
    assert command(owner, base, REVERSE, undo).status_code == 409
    reversal, entry = owner.get(base + "journals/").json()
    assert reversal["reversal_of"] == entry["id"] == original
    assert reversal["lines"] == [
        {"code": row["code"], "debit": row["credit"], "credit": row["debit"]}
        for row in entry["lines"]
    ]
    totals = {r["code"]: r for r in owner.get(base + "trial-balance/").json()}
    for code in ("TILL.1", "CAPITAL"):
        row = totals[code]
        assert Decimal(row["debit"]) == Decimal(row["credit"]) == Decimal("1234.25")


def test_ledger_privileges_immutability_and_line_sealing(book):
    owner, _, org, base = book
    assert command(owner, base, POST, journal()).status_code == 201
    with database_connection("perodeai_admin") as admin:
        protected = admin.execute(
            """
            SELECT count(*) FROM pg_class
            WHERE relnamespace = 'commerce_finance'::regnamespace AND relkind = 'r'
              AND relname IN ('books','accounts','commands','journals','lines')
              AND relrowsecurity AND relforcerowsecurity
              AND NOT has_table_privilege(
                  'perodeai_app', oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')
            """
        ).fetchone()[0]
        assert protected == 5
        # The deferred check needs to read ledger lines after the runtime
        # command returns, even on PostgreSQL 16. Keep it trigger-only.
        assert admin.execute(
            """
            SELECT prosecdef, pg_get_userbyid(proowner), proconfig,
                   has_function_privilege('perodeai_app', oid, 'EXECUTE')
            FROM pg_proc WHERE oid='commerce_finance.check_journal()'::regprocedure
            """
        ).fetchone() == (
            True,
            "perodeai_owner",
            ["search_path=pg_catalog, pg_temp"],
            False,
        )
        for statement in (
            "UPDATE commerce_finance.journals SET reference = reference",
            "UPDATE commerce_finance.commands SET action = action",
            "UPDATE commerce_finance.lines SET debit = debit",
        ):
            with pytest.raises(psycopg.errors.ObjectNotInPrerequisiteState):
                with admin.transaction(force_rollback=True):
                    admin.execute(statement + " WHERE organization_id = %s", [org])

        with pytest.raises(psycopg.errors.CheckViolation):
            with admin.transaction(force_rollback=True):
                admin.execute(
                    """
                    INSERT INTO commerce_finance.lines
                    SELECT organization_id, journal_id, line_count, line_count+1,
                           code, debit, credit
                    FROM commerce_finance.lines WHERE organization_id = %s LIMIT 1
                    """,
                    [org],
                )
