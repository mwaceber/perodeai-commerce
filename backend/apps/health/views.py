from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import HealthSerializer
from .services import database_is_ready


class LivenessView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    @extend_schema(
        operation_id="health_liveness",
        tags=["Health"],
        summary="Application liveness",
        responses={
            200: HealthSerializer,
        },
    )
    def get(self, request):
        response = Response(
            {"status": "ok"},
            status=status.HTTP_200_OK,
        )

        response["Cache-Control"] = "no-store"

        return response


class ReadinessView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    @extend_schema(
        operation_id="health_readiness",
        tags=["Health"],
        summary="Application readiness",
        responses={
            200: HealthSerializer,
            503: HealthSerializer,
        },
    )
    def get(self, request):
        if database_is_ready():
            response = Response(
                {"status": "ok"},
                status=status.HTTP_200_OK,
            )

        else:
            response = Response(
                {"status": "unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        response["Cache-Control"] = "no-store"

        return response
