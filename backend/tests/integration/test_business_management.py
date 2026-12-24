import itertools
import os
import re
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.db import connections
from django.test import Client, override_settings

from apps.accounts.security import (
    generate_token,
    token_digest,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("CI_BUSINESS_TESTS") != "1",
        reason="Requires disposable CI database.",
    ),
]

AUTH = "/api/v1/auth/"
ORG = "/api/v1/organizations/"

PASSWORD = "Granite-Forest-2026-Lantern!"

IP_SEQUENCE = itertools.count(1)


def new_client():
    return Client(
        enforce_csrf_checks=True,
        REMOTE_ADDR=(f"198.51.100.{next(IP_SEQUENCE)}"),
    )


def write(
    client,
    path,
    payload,
    method="post",
    **headers,
):
    csrf = client.get(AUTH + "csrf/").json()["csrf_token"]

    return getattr(client, method)(
        path,
        data=payload,
        content_type="application/json",
        HTTP_X_CSRFTOKEN=csrf,
        **headers,
    )


def activate_and_login(email, token):
    client = new_client()

    activation = write(
        client,
        AUTH + "activate/",
        {
            "token": token,
            "password": PASSWORD,
        },
    )

    assert activation.status_code == 204

    response = write(
        client,
        AUTH + "login/",
        {
            "email": email,
            "password": PASSWORD,
        },
    )

    assert response.status_code == 200

    principal_id = response.json()["user"]["principal_id"]

    return client, principal_id, email


def create_actor():
    email = f"day006-{uuid4().hex}@example.invalid"

    token = generate_token()

    database = settings.DATABASES["default"]

    with psycopg.connect(
        dbname=database["NAME"],
        host=database["HOST"],
        port=database["PORT"],
        user="perodeai_tenant_operator",
        password=os.environ["CI_OPERATOR_PASSWORD"],
        connect_timeout=5,
    ) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT identity.invite_account(
                    %s, NULL::UUID, %s, %s
                )
                """,
                [
                    email,
                    make_password(None),
                    token_digest(token),
                ],
            )

    return activate_and_login(email, token)


def business_payload():
    return {
        "slug": f"ci-{uuid4().hex}",
        "display_name": "Day 006 Test Business",
        "business_type": "retail",
        "base_currency": "TZS",
        "timezone": "Africa/Dar_es_Salaam",
        "branch_name": "Main Branch",
    }


def onboard(client, payload=None, key=None):
    return write(
        client,
        ORG + "onboard/",
        payload or business_payload(),
        HTTP_IDEMPOTENCY_KEY=(key or str(uuid4())),
    )


def create_business(client):
    response = onboard(client)

    assert response.status_code == 201

    return response.json()["organization_id"]


def extract_token(message):
    match = re.search(
        r"(?m)^[A-Za-z0-9_-]{43}$",
        message.body,
    )

    assert match is not None

    return match.group(0)


def invite_existing(
    owner,
    organization_id,
    email,
    role="staff",
    scope="all",
    branch_ids=None,
):
    with override_settings(
        EMAIL_BACKEND=("django.core.mail.backends.locmem.EmailBackend")
    ):
        response = write(
            owner,
            f"{ORG}{organization_id}/invitations/",
            {
                "email": email,
                "role_code": role,
                "branch_scope": scope,
                "branch_ids": branch_ids or [],
            },
        )

        assert response.status_code == 201

        token = extract_token(mail.outbox[-1])

    return response.json()["invitation_id"], token


def accept_invitation(client, token):
    return write(
        client,
        ORG + "invitations/accept/",
        {"token": token},
    )


def member_payload(
    role,
    status="active",
    scope="all",
    branch_ids=None,
):
    return {
        "role_code": role,
        "status": status,
        "branch_scope": scope,
        "branch_ids": branch_ids or [],
    }


def test_onboarding_idempotency_and_isolation():
    owner, _, _ = create_actor()
    outsider, _, _ = create_actor()

    payload = business_payload()
    key = str(uuid4())

    first = onboard(owner, payload, key)

    assert first.status_code == 201

    org_id = first.json()["organization_id"]

    replay = onboard(owner, payload, key)

    assert replay.status_code == 200
    assert replay.json()["replayed"] is True

    assert replay.json()["organization_id"] == org_id

    changed = {
        **payload,
        "display_name": "Different Business",
    }

    conflict = onboard(owner, changed, key)

    assert conflict.status_code == 409

    organizations = owner.get(ORG).json()

    assert len(organizations) == 1

    branches = owner.get(f"{ORG}{org_id}/branches/").json()

    assert len(branches) == 1
    assert branches[0]["code"] == "MAIN"

    members = owner.get(f"{ORG}{org_id}/members/").json()

    assert len(members) == 1
    assert members[0]["role_code"] == "owner"

    denied = outsider.get(f"{ORG}{org_id}/members/")

    assert denied.status_code == 403


def test_concurrent_onboarding_creates_one_business():
    owner, _, _ = create_actor()

    session_key = owner.cookies[settings.SESSION_COOKIE_NAME].value

    payload = business_payload()
    key = str(uuid4())

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    def attempt(client):
        try:
            response = onboard(
                client,
                payload,
                key,
            )

            return (
                response.status_code,
                response.json(),
            )

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(status for status, _ in results) == [200, 201]

    identifiers = {result["organization_id"] for _, result in results}

    assert len(identifiers) == 1

    assert len(owner.get(ORG).json()) == 1


def test_new_employee_invitation_lifecycle():
    owner, _, _ = create_actor()
    outsider, _, _ = create_actor()

    organization_id = create_business(owner)

    employee_email = f"employee-{uuid4().hex}@example.invalid"

    with override_settings(
        EMAIL_BACKEND=("django.core.mail.backends.locmem.EmailBackend")
    ):
        result = write(
            owner,
            f"{ORG}{organization_id}/invitations/",
            {
                "email": employee_email,
                "role_code": "staff",
                "branch_scope": "all",
            },
        )

        assert result.status_code == 201
        assert "activation_required" not in result.json()

        messages = [
            message for message in mail.outbox if message.to == [employee_email]
        ]

        assert len(messages) == 2

        activation_token = extract_token(messages[0])
        membership_token = extract_token(messages[1])

    # A different authenticated identity cannot
    # accept the invitation even if it has the token.

    denied = accept_invitation(
        outsider,
        membership_token,
    )

    assert denied.status_code == 400

    employee, principal_id, _ = activate_and_login(
        employee_email,
        activation_token,
    )

    # Account activation alone creates no membership.

    assert employee.get(ORG).json() == []

    accepted = accept_invitation(
        employee,
        membership_token,
    )

    assert accepted.status_code == 201

    assert accepted.json()["organization_id"] == organization_id

    assert (
        accept_invitation(
            employee,
            membership_token,
        ).status_code
        == 400
    )

    members = owner.get(f"{ORG}{organization_id}/members/").json()

    assert any(
        member["principal_id"] == principal_id and member["role_code"] == "staff"
        for member in members
    )

    assert employee.get(f"{ORG}{organization_id}/members/").status_code == 403


def test_cancelled_and_replaced_invitations():
    owner, _, _ = create_actor()
    employee, _, email = create_actor()

    organization_id = create_business(owner)

    first_id, old_token = invite_existing(
        owner,
        organization_id,
        email,
    )

    second_id, new_token = invite_existing(
        owner,
        organization_id,
        email,
    )

    assert first_id != second_id
    url = ORG + "invitations/preview/"
    assert write(owner, url, {"token": new_token}).status_code == 400
    assert write(employee, url, {"token": old_token}).status_code == 400
    preview = write(employee, url, {"token": new_token})
    assert preview.status_code == 200
    details = preview.json()
    assert details["business"] == "Day 006 Test Business" and details["role"] == "staff"
    assert set(details) == {"business", "slug", "branch_scope", "branches", "role"}
    assert employee.get(ORG).json() == []

    assert (
        accept_invitation(
            employee,
            old_token,
        ).status_code
        == 400
    )

    cancelled = write(
        owner,
        f"{ORG}{organization_id}/invitations/{second_id}/cancel/",
        {},
    )

    assert cancelled.status_code == 204
    assert write(employee, url, {"token": new_token}).status_code == 400

    assert (
        accept_invitation(
            employee,
            new_token,
        ).status_code
        == 400
    )

    assert employee.get(ORG).json() == []


def test_branch_scope_settings_and_revocation():
    owner, _, _ = create_actor()
    manager, manager_id, manager_email = create_actor()

    organization_id = create_business(owner)
    other_org = create_business(owner)

    base = f"{ORG}{organization_id}/"

    settings_result = write(
        owner,
        base + "settings/",
        {
            "language_code": "sw",
            "week_starts_on": 1,
            "receipt_footer": "Asante kwa kununua.",
        },
        method="put",
    )

    assert settings_result.status_code == 200

    assert settings_result.json()["language_code"] == "sw"

    main = owner.get(base + "branches/").json()[0]["id"]

    second = write(
        owner,
        base + "branches/",
        {
            "code": "SECOND",
            "name": "Second Branch",
        },
    )

    assert second.status_code == 201

    second_id = second.json()["id"]

    foreign_branch = owner.get(f"{ORG}{other_org}/branches/").json()[0]["id"]

    _, token = invite_existing(
        owner,
        organization_id,
        manager_email,
        role="manager",
        scope="assigned",
        branch_ids=[main],
    )

    assert (
        accept_invitation(
            manager,
            token,
        ).status_code
        == 201
    )

    visible = manager.get(base + "branches/").json()

    assert [row["id"] for row in visible] == [main]

    permitted = write(
        manager,
        base + f"branches/{main}/",
        {
            "name": "Updated Main",
            "status": "active",
        },
        method="put",
    )

    assert permitted.status_code == 200

    forbidden = write(
        manager,
        base + f"branches/{second_id}/",
        {
            "name": "Unauthorized",
            "status": "active",
        },
        method="put",
    )

    assert forbidden.status_code == 404

    assert (
        write(
            manager,
            base + "branches/",
            {
                "code": "UNAUTHORIZED",
                "name": "Unauthorized",
            },
        ).status_code
        == 403
    )

    assert (
        write(
            manager,
            base + "settings/",
            {
                "language_code": "en",
                "week_starts_on": 1,
                "receipt_footer": "",
            },
            method="put",
        ).status_code
        == 403
    )

    # Foreign branch identifiers cannot be granted
    # through the membership management interface.

    assert (
        write(
            owner,
            base + f"members/{manager_id}/",
            member_payload(
                "manager",
                scope="assigned",
                branch_ids=[foreign_branch],
            ),
            method="put",
        ).status_code
        == 400
    )

    # The previous assignment remains intact.

    assert len(manager.get(base + "branches/").json()) == 1

    assert (
        write(
            owner,
            base + f"members/{manager_id}/",
            member_payload(
                "manager",
                status="revoked",
                scope="assigned",
            ),
            method="put",
        ).status_code
        == 204
    )

    assert manager.get(base + "branches/").status_code == 403

    # Authentication survives tenant-only revocation.

    assert manager.get(AUTH + "me/").status_code == 200

    assert (
        write(
            owner,
            base + f"members/{manager_id}/",
            member_payload(
                "staff",
                scope="assigned",
            ),
            method="put",
        ).status_code
        == 204
    )

    assert manager.get(base + "branches/").json() == []


def test_ownership_transfer_and_role_hierarchy():
    owner, owner_id, _ = create_actor()
    admin, admin_id, admin_email = create_actor()
    staff, staff_id, staff_email = create_actor()

    organization_id = create_business(owner)

    base = f"{ORG}{organization_id}/"

    _, admin_token = invite_existing(
        owner,
        organization_id,
        admin_email,
        role="admin",
    )

    assert (
        accept_invitation(
            admin,
            admin_token,
        ).status_code
        == 201
    )

    _, staff_token = invite_existing(
        admin,
        organization_id,
        staff_email,
    )

    assert (
        accept_invitation(
            staff,
            staff_token,
        ).status_code
        == 201
    )

    # Administrators cannot appoint administrators.

    assert (
        write(
            admin,
            base + "invitations/",
            {
                "email": "forbidden@example.invalid",
                "role_code": "admin",
                "branch_scope": "all",
            },
        ).status_code
        == 403
    )

    # Administrators cannot promote ordinary staff
    # to administrative authority.

    assert (
        write(
            admin,
            base + f"members/{staff_id}/",
            member_payload("admin"),
            method="put",
        ).status_code
        == 403
    )

    # Primary owner cannot be revoked.

    assert (
        write(
            admin,
            base + f"members/{owner_id}/",
            member_payload(
                "staff",
                status="revoked",
            ),
            method="put",
        ).status_code
        == 403
    )

    # Ownership requires password confirmation.

    invalid = write(
        owner,
        base + "ownership-transfers/",
        {
            "target_principal_id": admin_id,
            "password": "incorrect-password",
        },
    )

    assert invalid.status_code == 403

    request = write(
        owner,
        base + "ownership-transfers/",
        {
            "target_principal_id": admin_id,
            "password": PASSWORD,
        },
    )

    assert request.status_code == 201

    transfer_id = request.json()["transfer_id"]

    resolution_url = base + f"ownership-transfers/{transfer_id}/resolve/"

    assert (
        write(
            staff,
            resolution_url,
            {
                "action": "accept",
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )

    accepted = write(
        admin,
        resolution_url,
        {
            "action": "accept",
            "password": PASSWORD,
        },
    )

    assert accepted.status_code == 200

    members = admin.get(base + "members/").json()

    owners = [
        member["principal_id"] for member in members if member["role_code"] == "owner"
    ]

    assert owners == [admin_id]

    roles = {member["principal_id"]: member["role_code"] for member in members}

    assert roles[owner_id] == "admin"

    # The consumed transfer cannot be replayed.

    assert (
        write(
            admin,
            resolution_url,
            {
                "action": "accept",
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )

    # Ownership authority has actually moved.

    assert (
        write(
            owner,
            base + "invitations/",
            {
                "email": "another@example.invalid",
                "role_code": "admin",
                "branch_scope": "all",
            },
        ).status_code
        == 403
    )

    events = admin.get(base + "audit-events/").json()

    assert any(
        event["event"] == "ownership_transfers.update"
        and event["details"].get("new_status") == "accepted"
        for event in events
    )

    assert "token_digest" not in str(events)

    assert staff.get(base + "audit-events/").status_code == 403


def test_cross_tenant_mutations_and_csrf():
    owner_a, _, _ = create_actor()
    owner_b, _, _ = create_actor()

    organization_a = create_business(owner_a)
    organization_b = create_business(owner_b)

    base_a = f"{ORG}{organization_a}/"
    base_b = f"{ORG}{organization_b}/"

    # Authenticated session without CSRF.

    denied_csrf = owner_a.post(
        base_a + "branches/",
        data={
            "code": "INVALID",
            "name": "Invalid Branch",
        },
        content_type="application/json",
    )

    assert denied_csrf.status_code == 403

    # Legitimate owner of A cannot administer B.

    assert (
        write(
            owner_a,
            base_b + "branches/",
            {
                "code": "FORBIDDEN",
                "name": "Forbidden",
            },
        ).status_code
        == 403
    )

    assert (
        write(
            owner_a,
            base_b + "settings/",
            {
                "language_code": "sw",
                "week_starts_on": 1,
                "receipt_footer": "Unauthorized",
            },
            method="put",
        ).status_code
        == 403
    )

    assert owner_a.get(base_b + "audit-events/").status_code == 403

    assert len(owner_b.get(base_b + "branches/").json()) == 1


def test_concurrent_membership_acceptance():
    owner, _, _ = create_actor()
    employee, employee_id, email = create_actor()

    organization_id = create_business(owner)

    _, token = invite_existing(
        owner,
        organization_id,
        email,
    )

    session_key = employee.cookies[settings.SESSION_COOKIE_NAME].value

    clients = [new_client(), new_client()]

    for client in clients:
        client.cookies[settings.SESSION_COOKIE_NAME] = session_key

    def attempt(client):
        try:
            return accept_invitation(
                client,
                token,
            ).status_code

        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, clients))

    assert sorted(results) == [201, 400]

    members = owner.get(f"{ORG}{organization_id}/members/").json()

    matching_members = [
        member for member in members if member["principal_id"] == employee_id
    ]

    assert len(matching_members) == 1


def test_ownership_transfer_cancellation():
    owner, owner_id, _ = create_actor()
    admin, admin_id, email = create_actor()

    organization_id = create_business(owner)

    _, token = invite_existing(
        owner,
        organization_id,
        email,
        role="admin",
    )

    assert (
        accept_invitation(
            admin,
            token,
        ).status_code
        == 201
    )

    base = f"{ORG}{organization_id}/"

    transfer = write(
        owner,
        base + "ownership-transfers/",
        {
            "target_principal_id": admin_id,
            "password": PASSWORD,
        },
    )

    assert transfer.status_code == 201

    transfer_id = transfer.json()["transfer_id"]

    url = base + f"ownership-transfers/{transfer_id}/resolve/"

    assert (
        write(
            owner,
            url,
            {
                "action": "cancel",
                "password": PASSWORD,
            },
        ).status_code
        == 200
    )

    assert (
        write(
            admin,
            url,
            {
                "action": "accept",
                "password": PASSWORD,
            },
        ).status_code
        == 403
    )

    members = owner.get(base + "members/").json()

    assert [
        member["principal_id"] for member in members if member["role_code"] == "owner"
    ] == [owner_id]
