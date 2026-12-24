"""Read-only fit decisions over a freshly authorized, published projection.

No prompt parsing, transport, persistence, queue writes or checkout capability.
The caller supplies trusted scope and current evidence on every turn and review.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID


@dataclass(frozen=True)
class Scope:
    organization: UUID
    shop: UUID
    collection: UUID
    market: str
    locale: str


@dataclass(frozen=True)
class Question:
    model: str
    system: str
    subject: str
    unit: str
    length: Decimal | None
    check_width: bool = False
    width: Decimal | None = None


@dataclass(frozen=True)
class GuideRow:
    id: UUID
    variant: UUID
    size: str
    length: tuple[Decimal, Decimal]
    width: tuple[Decimal, Decimal] | None = None


@dataclass(frozen=True)
class Guide:
    scope: Scope
    model: str
    revision: UUID
    subject: str
    system: str
    unit: str
    approved_by: UUID | None
    expires: datetime
    withdrawn: bool
    rows: tuple[GuideRow, ...]


@dataclass(frozen=True)
class Offer:
    scope: Scope
    model: str
    variant: UUID
    size: str
    system: str
    published: bool
    available: bool
    expires: datetime


@dataclass(frozen=True)
class Evidence:
    enabled: bool
    guides: tuple[Guide, ...]
    offers: tuple[Offer, ...]


@dataclass(frozen=True)
class Citation:
    scope: Scope
    revision: UUID
    model: str
    system: str
    subject: str
    unit: str
    row: GuideRow


@dataclass(frozen=True)
class Decision:
    reason: str
    citation: Citation | None = None


def valid(value):
    return isinstance(value, Decimal) and value.is_finite() and value > 0


def contains(bounds, value):
    low, high = bounds
    return valid(low) and valid(high) and low <= value <= high


def decide(
    scope: Scope, question: Question, evidence: Evidence, now: datetime
) -> Decision:
    """Produce a staff candidate only. Never infer width, units or a size conversion."""
    if not evidence.enabled:
        return Decision("disabled")
    if not question.model or not question.system:
        return Decision("clarify_model")
    if (
        question.subject not in ("foot", "garment")
        or question.unit not in ("cm", "mm", "in")
        or not valid(question.length)
    ):
        return Decision("clarify_measurement")
    offers = [
        o
        for o in evidence.offers
        if o.scope == scope
        and o.model == question.model
        and o.system == question.system
        and o.published
        and o.expires > now
    ]
    if not offers:
        return Decision("unavailable")
    guides = [
        g
        for g in evidence.guides
        if g.scope == scope
        and g.model == question.model
        and g.approved_by
        and not g.withdrawn
        and g.expires > now
    ]
    if len(guides) != 1:
        return Decision("guide_unavailable")
    guide = guides[0]
    if (guide.system, guide.subject, guide.unit) != (
        question.system,
        question.subject,
        question.unit,
    ):
        return Decision("clarify_measurement")
    rows = [row for row in guide.rows if contains(row.length, question.length)]
    if not rows:
        return Decision("outside_guide")
    if question.check_width or question.width is not None:
        if any(r.width is None for r in rows):
            return Decision("missing_width")
        if not valid(question.width):
            return Decision("clarify_width")
        rows = [r for r in rows if contains(r.width, question.width)]
    if len(rows) != 1:
        return Decision("ambiguous" if rows else "outside_guide")
    row = rows[0]
    variants = [o for o in offers if o.variant == row.variant]
    if len(variants) != 1 or not variants[0].available or variants[0].size != row.size:
        return Decision("unavailable")
    if not row.size or sum(r.id == row.id for r in guide.rows) != 1:
        return Decision("guide_unavailable")
    return Decision(
        "review",
        Citation(
            scope,
            guide.revision,
            guide.model,
            guide.system,
            guide.subject,
            guide.unit,
            row,
        ),
    )


@dataclass(frozen=True)
class Review:
    case: UUID
    reviewer: UUID
    citation: Citation
    reviewed_at: datetime


def shopper_decision(case: UUID, current: Decision, review: Review | None) -> Decision:
    """Only release a current, case-specific, staff-reviewed guide row."""
    if current.reason != "review" or not current.citation:
        return Decision(current.reason)
    if review is None:
        return Decision("awaiting_review")
    if review.case != case or review.citation != current.citation:
        return Decision("changed")
    return Decision("answer", current.citation)
