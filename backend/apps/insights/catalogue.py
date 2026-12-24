"""Conservative literal catalogue search shared by guest and staff views."""

import re
from decimal import Decimal

BUDGET = re.compile(
    r"(?:(?P<term>.+?)\s+)?(?:under|below|chini ya)\s+"
    r"(?:(?P<currency>[A-Za-z]{3})\s*)?"
    r"(?P<amount>(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,14})(?:\.[0-9]{1,4})?)",
    re.IGNORECASE | re.ASCII,
)


def budget_filter(phrase):
    """Reject malformed constraints by leaving the whole literal search intact."""
    match = BUDGET.fullmatch(phrase.strip())
    if not match:
        return phrase, None, None
    value = Decimal(match["amount"].replace(",", ""))
    if value >= 10**14:
        return phrase, None, None
    return (match["term"] or "").strip(), value, (match["currency"] or "").upper()
