"""Local workpaper only. No issuance, submission, storage of tax IDs or rate inference."""

from decimal import Decimal, localcontext

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounting.views import AccountingJSONParser
from apps.accounts.security import request_uuid
from apps.accounts.views import NoStoreAPIView
from apps.integrity.transactions import strict_validate
from apps.sales.serializers import AmountField
from apps.tenancy.onboarding import actor_arguments, json_call


class TaxLine(s.Serializer):
    line = s.IntegerField(min_value=1, max_value=100)
    category = s.CharField(max_length=40)
    included_vat = AmountField()


class FiscalInputs(s.Serializer):
    sale_id = s.UUIDField()
    seller_name = s.CharField(max_length=200, required=False)
    seller_tin = s.CharField(max_length=40, required=False)
    seller_vrn = s.CharField(max_length=40, required=False)
    buyer_required = s.BooleanField(required=False)
    buyer_name = s.CharField(max_length=200, required=False)
    buyer_address = s.CharField(max_length=300, required=False)
    buyer_tin = s.CharField(max_length=40, required=False)
    buyer_vrn = s.CharField(max_length=40, required=False)
    taxes = TaxLine(many=True, max_length=100, required=False)


def preview(snapshot, data):
    required = ["seller_name", "seller_tin", "seller_vrn", "buyer_required", "taxes"]
    if data.get("buyer_required"):
        required += ["buyer_name", "buyer_address", "buyer_tin", "buyer_vrn"]
    missing = [key for key in required if key not in data]
    if snapshot["currency"] != "TZS":
        missing.append("currency_review")
    if snapshot["fiscal_reference"]:
        missing.append("already_referenced")
    if Decimal(snapshot["credit"]):
        missing.append("adjustment_review")
    with localcontext() as ctx:
        ctx.prec = 48
        lines = {line["line"]: line for line in snapshot["lines"]}
        if sum(Decimal(line["total"]) for line in lines.values()) != Decimal(
            snapshot["total"]
        ):
            raise ValidationError("Commercial totals disagree.")
        if "taxes" in data:
            taxes = {t["line"]: t for t in data["taxes"]}
            if set(taxes) != set(lines) or len(taxes) != len(data["taxes"]):
                raise ValidationError(
                    "Supply exactly one classification per sale line."
                )
            for key, line in lines.items():
                vat = taxes[key]["included_vat"]
                if vat > Decimal(line["total"]):
                    raise ValidationError("Included VAT exceeds the line amount.")
                line.update(category=taxes[key]["category"], included_vat=str(vat))
            total_vat = sum(t["included_vat"] for t in taxes.values())
            snapshot.update(
                included_vat=str(total_vat),
                exclusive=str(Decimal(snapshot["total"]) - total_vat),
            )
    return {**snapshot, "review": missing, "status": "draft_only", "can_submit": False}


class FiscalPreview(NoStoreAPIView):
    parser_classes = [AccountingJSONParser]

    @extend_schema(tags=["Store"], request=FiscalInputs, responses=OpenApiTypes.OBJECT)
    def post(self, request, organization_id):
        data = strict_validate(FiscalInputs, request.data)
        snapshot = json_call(
            "SELECT platform.bill_review(%s,%s,%s,%s,'fiscal',0,%s)::text",
            [
                *actor_arguments(request),
                organization_id,
                request_uuid(request),
                data["sale_id"],
            ],
        )
        return Response(preview(snapshot, data))
