from rest_framework import serializers


class AuthInput(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and data.keys() - self.fields.keys():
            raise serializers.ValidationError({"fields": ["Unexpected input."]})
        return super().to_internal_value(data)


class LoginSerializer(AuthInput):
    email = serializers.EmailField(
        max_length=254,
    )

    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class TokenCompletionSerializer(AuthInput):
    token = serializers.RegexField(
        regex=r"^[A-Za-z0-9_-]{43}$",
        write_only=True,
    )

    password = serializers.CharField(
        min_length=15,
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class PasswordResetRequestSerializer(AuthInput):
    email = serializers.EmailField(
        max_length=254,
    )


class PasswordChangeSerializer(AuthInput):
    current_password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )

    new_password = serializers.CharField(
        min_length=15,
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class IdentitySerializer(serializers.Serializer):
    principal_id = serializers.UUIDField()

    email = serializers.EmailField()

    email_verified = serializers.BooleanField()


class FactorInput(AuthInput):
    code = serializers.RegexField(r"^(?:[0-9]{6}|[a-f0-9]{32})$", write_only=True)
    email_code = serializers.RegexField(
        r"^[a-f0-9]{16}$", required=False, write_only=True
    )
    replace = serializers.BooleanField(default=False)


class StepUpInput(AuthInput):
    code = serializers.RegexField(
        r"^[0-9]{6}$", max_length=6, trim_whitespace=False, write_only=True
    )


class ChallengeSerializer(serializers.Serializer):
    challenge = serializers.ChoiceField(choices=["verify", "enroll"])
    setup_key = serializers.CharField(required=False)


class LoginResponseSerializer(serializers.Serializer):
    recovery_codes = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    user = IdentitySerializer()

    csrf_token = serializers.CharField()


class CSRFSerializer(serializers.Serializer):
    csrf_token = serializers.CharField()


class MessageSerializer(serializers.Serializer):
    message = serializers.CharField()


class ErrorDetailsSerializer(serializers.Serializer):
    code = serializers.CharField()

    message = serializers.CharField()

    request_id = serializers.CharField(
        allow_null=True,
    )

    details = serializers.JSONField(
        required=False,
    )


class ErrorSerializer(serializers.Serializer):
    error = ErrorDetailsSerializer()
