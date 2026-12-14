from apps.accounts.security import request_uuid
from apps.tenancy.onboarding import (
    actor_arguments,
    encode_payload,
    json_call,
)


def write_catalog(
    request,
    organization_id,
    action,
    payload,
    resource_id=None,
):
    return json_call(
        """
        SELECT commerce_catalog.customer_write(
            %s, %s, %s, %s, %s, %s::JSONB, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            action,
            resource_id,
            encode_payload(payload),
            request_uuid(request),
        ],
    )


def search_products(
    request,
    organization_id,
    *,
    search="",
    category_id=None,
    status=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_catalog.customer_search(
            %s, %s, %s, %s, %s, %s,
            %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            search,
            category_id,
            status,
            limit,
            offset,
            request_uuid(request),
        ],
    )


def read_catalog(
    request,
    organization_id,
    resource,
    *,
    resource_id=None,
    limit=50,
    offset=0,
):
    return json_call(
        """
        SELECT commerce_catalog.customer_read(
            %s, %s, %s, %s, %s, %s, %s, %s
        )::TEXT
        """,
        [
            *actor_arguments(request),
            organization_id,
            resource,
            resource_id,
            limit,
            offset,
            request_uuid(request),
        ],
    )
