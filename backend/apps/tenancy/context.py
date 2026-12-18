from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from django.db import DatabaseError, connection, transaction


class TenantAccessDenied(Exception):
    """The principal cannot access the required tenant."""


class TenantContextError(RuntimeError):
    """The database transaction context is unsafe."""


@contextmanager
def tenant_transaction(
    *,
    principal_id: UUID,
    organization_id: UUID,
) -> Iterator[None]:
    """
    Execute one tenant-scoped operation within an explicitly controlled
    database transaction.

    The principal ID must originate from verified server-side authentication.
    """

    if not isinstance(principal_id, UUID):
        raise TypeError("The principal_id must be a UUID.")

    if not isinstance(organization_id, UUID):
        raise TypeError("The organization_id must be a UUID")

    if connection.settings_dict["USER"] != "perodeai_app":
        raise TenantContextError("Tenant services require the runtime database role.")

    # With autocommit disabled, atomic() would only release a savepoint
    # and the caller's transaction would retain the tenant settings.
    if connection.in_atomic_block or not connection.get_autocommit():
        raise TenantContextError("Tenant context requires an outermost transaction.")

    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT 
                    session_user, current_user, tenancy.current_principal_id(),
                    tenancy.current_organization_id()
                """
            )

            (
                session_user,
                current_user,
                existing_principal,
                existing_organization,
            ) = cursor.fetchone()

            if session_user != "perodeai_app" or current_user != "perodeai_app":
                raise TenantContextError("Unexpected database execution authority.")

            if existing_principal is not None or existing_organization is not None:
                raise TenantContextError("Unexpected existing tenant context.")
            try:
                cursor.execute(
                    """
                    SELECT tenancy.set_context (%s, %s)
                    """,
                    [principal_id, organization_id],
                )
            except DatabaseError as exc:
                sqlstate = getattr(exc.__cause__, "sqlstate", None)
                if sqlstate == "42501":
                    raise TenantAccessDenied("Organization acess denied.") from exc
                raise

        yield
