"""Loopback-only P09 rehearsal. No production URL registration or database changes."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

from django.http import FileResponse
from django.urls import include, path
from django.views.decorators.http import require_safe
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.views import NoStoreAPIView, PublicAuthView
from apps.insights.fit import (
    Evidence,
    Guide,
    GuideRow,
    Offer,
    Question,
    Review,
    Scope,
    decide,
    shopper_decision,
)
from apps.integrity.transactions import strict_validate
from config.urls import urlpatterns as commerce_urls


@dataclass
class Case:
    id: UUID
    question: Question
    review: Review | None = None
    withdrawn: bool = False
    consent_at: datetime | None = None
    receipt: UUID | None = None
    assigned_to: UUID | None = None


class Trial:
    """One isolated, synthetic review desk. State expires with the test process."""

    def __init__(self, reviewer, locale):
        self.reviewer = reviewer
        self.scope = Scope(uuid4(), uuid4(), uuid4(), "US", locale)
        row = GuideRow(uuid4(), uuid4(), "8", (Decimal("25.5"), Decimal("26.0")))
        expires = datetime.now(UTC) + timedelta(hours=1)
        self.guide = Guide(
            self.scope,
            "Trail 1",
            uuid4(),
            "foot",
            "US men",
            "cm",
            reviewer,
            expires,
            False,
            (row,),
        )
        self.offer = Offer(
            self.scope, "Trail 1", row.variant, row.size, "US men", True, True, expires
        )
        self.cases = {}
        self.lock = Lock()

    def current(self, case):
        return decide(
            self.scope,
            case.question,
            Evidence(True, (self.guide,), (self.offer,)),
            datetime.now(UTC),
        )

    def describe(self, case, staff=False):
        result = self.current(case)
        if not staff:
            result = shopper_decision(case.id, result, case.review)
        reason = "withdrawn" if case.withdrawn else result.reason
        data = {"reason": reason, "receipt": case.receipt}
        if staff:
            data.update(
                id=case.id,
                revision=self.guide.revision,
                assigned=case.assigned_to is not None,
                guide_active=not self.guide.withdrawn,
                approved=case.review is not None,
            )
        if result.citation and not case.withdrawn:
            ref = result.citation
            data["source"] = dict(
                revision=ref.revision,
                row=ref.row.id,
                model=ref.model,
                system=ref.system,
                size=ref.row.size,
                unit=ref.unit,
                low=str(ref.row.length[0]),
                high=str(ref.row.length[1]),
            )
        return data

    def shopper(self, data):
        ticket = data["ticket"]
        op = data["action"]
        case = self.cases.get(ticket)
        if op == "ask":
            question = Question(
                data["model"],
                "US men",
                data["subject"],
                data["unit"],
                data["length"],
                data["width"],
            )
            if case is None:
                case = self.cases[ticket] = Case(uuid4(), question)
            elif question != case.question:
                raise ValidationError("Changed question")
        if case is None:
            raise PermissionDenied()
        if op == "handoff":
            if data.get("consent") is not True:
                raise ValidationError("Consent required")
            # The locked local queue accepts exactly one reference per case.
            if case.receipt is None:
                case.consent_at = datetime.now(UTC)
                case.receipt = uuid4()
        return self.describe(case)

    def staff(self, actor, data):
        if actor != self.reviewer:
            raise PermissionDenied()
        op = data["action"]
        if op == "list":
            return {
                "items": [self.describe(case, True) for case in self.cases.values()]
            }
        case = next((c for c in self.cases.values() if c.id == data.get("id")), None)
        if not case:
            raise PermissionDenied()
        if op == "assign":
            if not case.receipt or not case.consent_at:
                raise ValidationError("No accepted handoff")
            case.assigned_to = actor
        elif op == "withdraw_answer":
            case.withdrawn = True
            case.review = None
        else:
            if data.get("revision") != self.guide.revision:
                raise ValidationError("Guide changed")
            if op == "withdraw_guide":
                self.guide = replace(self.guide, withdrawn=True)
                for existing in self.cases.values():
                    existing.review = None
            elif op == "approve":
                candidate = self.current(case).citation
                if (
                    case.withdrawn
                    or not candidate
                    or candidate.row.id != data.get("row")
                ):
                    raise ValidationError("No current row")
                case.review = Review(case.id, actor, candidate, datetime.now(UTC))
        return self.describe(case, True)


trials: dict[UUID, Trial] = {}


class ShopperRequest(serializers.Serializer):
    ticket = serializers.UUIDField()
    action = serializers.ChoiceField(choices=["ask", "check", "handoff"])
    model = serializers.CharField(max_length=64, required=False)
    subject = serializers.ChoiceField(choices=["", "foot", "garment"], required=False)
    unit = serializers.ChoiceField(choices=["", "cm", "mm", "in"], required=False)
    length = serializers.DecimalField(6, 2, required=False, allow_null=True)
    width = serializers.BooleanField(required=False)
    consent = serializers.BooleanField(required=False)


class StaffRequest(serializers.Serializer):
    action = serializers.ChoiceField(
        choices=["list", "approve", "withdraw_guide", "withdraw_answer", "assign"]
    )
    id = serializers.UUIDField(required=False)
    revision = serializers.UUIDField(required=False)
    row = serializers.UUIDField(required=False)


class Shopper(PublicAuthView):
    def post(self, request, trial):
        data = strict_validate(ShopperRequest, request.data)
        if data["ticket"].version != 4 or trial not in trials:
            raise PermissionDenied()
        if (
            data["action"] == "ask"
            and not {"model", "subject", "unit", "length", "width"} <= data.keys()
        ):
            raise ValidationError("Missing fields")
        if data["action"] == "handoff" and request.data.get("consent") is not True:
            raise ValidationError("Consent required")
        desk = trials[trial]
        with desk.lock:
            return Response(desk.shopper(data))


class Reviewer(NoStoreAPIView):
    def post(self, request, trial):
        data = strict_validate(StaffRequest, request.data)
        if trial not in trials:
            raise PermissionDenied()
        desk = trials[trial]
        with desk.lock:
            return Response(desk.staff(UUID(str(request.user.pk)), data))


@require_safe
def shell(request, trial, filename):
    response = FileResponse((Path(__file__).parent / filename).open("rb"))
    response["Cache-Control"] = "no-store"
    response["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return response


urlpatterns = [
    path(
        "trial/<uuid:trial>/",
        include(
            [
                path("", shell, {"filename": "fit.html"}),
                path("fit.js", shell, {"filename": "fit.js"}),
                path("question/", Shopper.as_view()),
                path("review/", Reviewer.as_view()),
            ]
        ),
    ),
    *commerce_urls,
]
