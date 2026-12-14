from apps.accounts.security import request_uuid
from apps.tenancy.onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
)


def sales_command(
    request,
    organization_id,
    idempotency_key,
    action,
    payload,
):
    return json_call(
        """
        SELECT commerce_sales.customer_command(
            %s, %s, %s, %s,
            %s, %s::JSONB, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            idempotency_key,
            action,
            encode_payload(payload),
            request_uuid(request),
        ],
    )


def read_sales(
    request,
    organization_id,
    resource,
    *,
    sale_id=None,
    warehouse_id=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_sales.customer_read(
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            sale_id,
            warehouse_id,
            limit,
            offset,
            request_uuid(request),
        ],
    )
