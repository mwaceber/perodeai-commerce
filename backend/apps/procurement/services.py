from apps.accounts.security import request_uuid
from apps.integrity.transactions import execute_command
from apps.tenancy.onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
)


def procurement_command(
    request,
    organization_id,
    idempotency_key,
    action,
    payload,
):
    correlation_id = request_uuid(request)

    return execute_command(
        domain="procurement",
        action=action,
        request_id=correlation_id,
        statement="""
            SELECT commerce_procurement.customer_command(
                %s, %s, %s, %s,
                %s, %s::JSONB, %s
            )::TEXT
        """,
        parameters=[
            *actor_arguments(request),
            organization_id,
            idempotency_key,
            action,
            encode_payload(payload),
            correlation_id,
        ],
    )


def read_procurement(
    request,
    organization_id,
    resource,
    *,
    purchase_order_id=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_procurement.customer_read_exact(
            %s, %s, %s, %s,
            %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            purchase_order_id,
            limit,
            offset,
            request_uuid(request),
        ],
    )
