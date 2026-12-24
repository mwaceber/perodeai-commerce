from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from drf_spectacular.utils import extend_schema
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import factors, serializers, services


def identity_payload(user):
    return {
        "principal_id": user.pk,
        "email": user.email,
        "email_verified": (user.email_verified_at is not None),
    }


class NoStoreAPIView(APIView):
    def finalize_response(
        self,
        request,
        response,
        *args,
        **kwargs,
    ):
        response = super().finalize_response(
            request,
            response,
            *args,
            **kwargs,
        )

        response["Cache-Control"] = "no-store"

        return response


@method_decorator(csrf_protect, name="dispatch")
class PublicAuthView(NoStoreAPIView):
    authentication_classes = []

    permission_classes = [AllowAny]

    parser_classes = [JSONParser]


class CSRFView(PublicAuthView):
    @extend_schema(
        operation_id="auth_csrf",
        tags=["Authentication"],
        responses=serializers.CSRFSerializer,
    )
    def get(self, request):
        return Response(
            {
                "csrf_token": get_token(request._request),
            }
        )


class LoginView(PublicAuthView):
    @extend_schema(
        operation_id="auth_login",
        tags=["Authentication"],
        request=serializers.LoginSerializer,
        responses={
            200: serializers.LoginResponseSerializer,
            202: serializers.ChallengeSerializer,
            503: serializers.ErrorSerializer,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.LoginSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        user, challenge = services.login_account(
            request._request,
            **serializer.validated_data,
        )

        if challenge:
            return Response(challenge, status=202)
        return Response(
            {
                "user": identity_payload(user),
                "csrf_token": get_token(request._request),
            }
        )


class FactorView(PublicAuthView):
    @extend_schema(
        operation_id="auth_factor",
        tags=["Authentication"],
        request=serializers.FactorInput,
        responses={
            200: serializers.LoginResponseSerializer,
            202: serializers.ChallengeSerializer,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
            503: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.FactorInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, result = factors.verify(request._request, **serializer.validated_data)
        if user is None:
            return Response(result, status=202)
        services.establish_session(request._request, user, verified=True)
        return Response(
            {
                **result,
                "user": identity_payload(user),
                "csrf_token": get_token(request._request),
            }
        )


class ActivationView(PublicAuthView):
    @extend_schema(
        operation_id="auth_activate",
        tags=["Authentication"],
        request=serializers.TokenCompletionSerializer,
        responses={
            204: None,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.TokenCompletionSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        services.complete_credential_token(
            request._request,
            purpose="activation",
            **serializer.validated_data,
        )

        return Response(status=204)


class PasswordResetRequestView(PublicAuthView):
    @extend_schema(
        operation_id="auth_password_reset_request",
        tags=["Authentication"],
        request=(serializers.PasswordResetRequestSerializer),
        responses={
            202: serializers.MessageSerializer,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.PasswordResetRequestSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        services.request_password_reset(
            request._request,
            **serializer.validated_data,
        )

        return Response(
            {
                "message": (
                    "If the account is eligible, recovery instructions will be sent."
                ),
            },
            status=202,
        )


class PasswordResetConfirmView(PublicAuthView):
    @extend_schema(
        operation_id="auth_password_reset_confirm",
        tags=["Authentication"],
        request=serializers.TokenCompletionSerializer,
        responses={
            204: None,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.TokenCompletionSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        services.complete_credential_token(
            request._request,
            purpose="reset",
            **serializer.validated_data,
        )

        return Response(status=204)


class CurrentIdentityView(NoStoreAPIView):
    @extend_schema(
        operation_id="auth_current_identity",
        tags=["Authentication"],
        responses={
            200: serializers.IdentitySerializer,
            403: serializers.ErrorSerializer,
        },
    )
    def get(self, request):
        return Response(identity_payload(request.user))


class StepUpView(NoStoreAPIView):
    allow_stale_factor = True
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="auth_step_up",
        tags=["Authentication"],
        request=serializers.StepUpInput,
        description="A fresh, unused authenticator code renews write access for 15 minutes. Retry the original request with the same command key after HTTP 204.",
        responses={
            204: None,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
            503: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.StepUpInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        factors.step_up(request._request, serializer.validated_data["code"])
        return Response(status=204)


class LogoutView(NoStoreAPIView):
    allow_stale_factor = True

    @extend_schema(
        operation_id="auth_logout",
        tags=["Authentication"],
        request=None,
        responses={
            204: None,
            403: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        services.logout_account(request._request)

        return Response(status=204)


class PasswordChangeView(NoStoreAPIView):
    parser_classes = [JSONParser]

    @extend_schema(
        operation_id="auth_password_change",
        tags=["Authentication"],
        request=serializers.PasswordChangeSerializer,
        responses={
            204: None,
            400: serializers.ErrorSerializer,
            403: serializers.ErrorSerializer,
            429: serializers.ErrorSerializer,
        },
    )
    def post(self, request):
        serializer = serializers.PasswordChangeSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        services.change_account_password(
            request._request,
            **serializer.validated_data,
        )

        return Response(status=204)
