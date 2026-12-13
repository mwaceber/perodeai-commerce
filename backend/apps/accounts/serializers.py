from rest_framework import serializers


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
    )

    password = serializers.CharField(
        max_length=128,
        trim_whitespace=False,
        write_only=True,
    )


class TokenCompletionSerializer(serializers.Serializer):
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


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(
        max_length=254,
    )


class PasswordChangeSerializer(serializers.Serializer):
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


class LoginResponseSerializer(serializers.Serializer):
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
