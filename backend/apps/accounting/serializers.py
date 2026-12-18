from decimal import Decimal

from rest_framework import serializers

ACCOUNT_CODE = r"^[A-Z0-9][A-Z0-9._-]{0,23}$"
CLASSIFICATIONS = ("asset", "liability", "equity", "revenue", "expense")


class EnableAccountingSerializer(serializers.Serializer):
    """Enable accounting from the time of this request."""


class AccountCreateSerializer(serializers.Serializer):
    code = serializers.RegexField(ACCOUNT_CODE)
    name = serializers.CharField(max_length=100)
    classification = serializers.ChoiceField(choices=CLASSIFICATIONS)
    parent_code = serializers.RegexField(ACCOUNT_CODE, required=False)


class AccountStatusSerializer(serializers.Serializer):
    code = serializers.RegexField(ACCOUNT_CODE)
    active = serializers.BooleanField()


class JournalAmountField(serializers.DecimalField):
    def __init__(self, **kwargs):
        super().__init__(
            max_digits=30,
            decimal_places=6,
            min_value=Decimal(0),
            default=Decimal("0.000000"),
            **kwargs,
        )


class JournalLineSerializer(serializers.Serializer):
    code = serializers.RegexField(ACCOUNT_CODE)
    debit = JournalAmountField()
    credit = JournalAmountField()

    def validate(self, attrs):
        if (attrs["debit"] > 0) == (attrs["credit"] > 0):
            raise serializers.ValidationError("Enter either a debit or a credit.")
        return attrs


class JournalPostSerializer(serializers.Serializer):
    reference = serializers.CharField(max_length=120)
    posting_date = serializers.DateField()
    currency = serializers.RegexField(r"^[A-Z]{3}$")
    lines = JournalLineSerializer(many=True, min_length=2, max_length=100)


class JournalReverseSerializer(serializers.Serializer):
    journal_id = serializers.UUIDField()
    reference = serializers.CharField(max_length=120)
    posting_date = serializers.DateField()


class PeriodCloseSerializer(serializers.Serializer):
    through = serializers.DateField()


class AccountingResultSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    replayed = serializers.BooleanField()


class AccountingQuerySerializer(serializers.Serializer):
    limit = serializers.IntegerField(min_value=1, max_value=100, default=50)
    offset = serializers.IntegerField(min_value=0, max_value=2_147_483_647, default=0)


class AccountReadSerializer(AccountCreateSerializer):
    id = serializers.UUIDField()
    parent_code = serializers.RegexField(ACCOUNT_CODE, allow_null=True)
    active = serializers.BooleanField()
    system = serializers.BooleanField()


class JournalReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    actor_id = serializers.UUIDField()
    request_id = serializers.UUIDField(allow_null=True)
    source = serializers.CharField()
    source_id = serializers.UUIDField()
    posting_date = serializers.DateField()
    posted_at = serializers.DateTimeField()
    currency = serializers.CharField()
    reference = serializers.CharField()
    reversal_of = serializers.UUIDField(allow_null=True)
    lines = JournalLineSerializer(many=True)


class TrialBalanceSerializer(serializers.Serializer):
    code = serializers.RegexField(ACCOUNT_CODE)
    classification = serializers.ChoiceField(choices=CLASSIFICATIONS)
    debit = serializers.DecimalField(max_digits=None, decimal_places=6)
    credit = serializers.DecimalField(max_digits=None, decimal_places=6)
    currency = serializers.CharField()


class AccountingSettingsSerializer(serializers.Serializer):
    organization_id = serializers.UUIDField()
    currency = serializers.CharField()
    enabled_at = serializers.DateTimeField()
    closed_through = serializers.DateField(allow_null=True)
