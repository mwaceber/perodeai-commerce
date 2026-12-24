"""Offline P05 replay for one uninterrupted, single-SKU local calendar."""

import csv
import json
import re
import sys
from collections import Counter, deque
from datetime import date
from decimal import Decimal, localcontext
from typing import NamedTuple

from .metrics import ratio, stock_scenario

FIELDS = (
    "day",
    "unit_code",
    "opening_available",
    "units_sold",
    "stockout",
    "lead_days",
    "pending_orders",
    "prior_review",
)
UNITS = frozenset("EA DOZ G KG MG ML L MM CM M MIN H".split())


def quantity(value):
    if value == "":
        return None
    if not re.fullmatch(r"[0-9]{1,18}(?:[.][0-9]{1,6})?", value):
        raise ValueError("Invalid quantity")
    return Decimal(value)


def parse(rows):
    last = unit = None
    for raw in rows:
        if len(raw) != len(FIELDS):
            raise ValueError("Unexpected column count")
        day, code, available, sold, outage, lead, pending, prior = raw
        current = date.fromisoformat(day)
        if current.isoformat() != day or (last and (current - last).days != 1):
            raise ValueError("Expected consecutive local dates")
        if code not in UNITS or (unit and code != unit):
            raise ValueError("Inconsistent unit")
        if lead and (not re.fullmatch("[1-9][0-9]{0,2}", lead) or int(lead) > 366):
            raise ValueError("Invalid lead time")
        if not re.fullmatch("[0-9]{1,9}", pending):
            raise ValueError("Invalid open order count")
        flags = {"0": False, "1": True, "": None}
        if outage not in flags or prior not in flags:
            raise ValueError("Expected a flag or missing observation")
        last, unit = current, code
        yield dict(
            unit_code=code,
            available=quantity(available),
            sold=quantity(sold),
            stockout=flags[outage],
            lead_days=int(lead) if lead else None,
            pending_orders=int(pending),
            prior=flags[prior],
        )


def replay(history, opening):
    # Only use information available at the start of this local trading day.
    sold = [r["sold"] for r in history]
    if opening["available"] is None or None in sold or not sum(sold):
        return None
    return stock_scenario(
        {
            "variant_id": "audit",
            "unit_code": opening["unit_code"],
            "available": opening["available"],
            "units_30d": sum(sold),
            "squares": sum(x * x for x in sold),
            "lead_days": opening["lead_days"],
            "pending_orders": opening["pending_orders"],
            "price": None,
            "unit_cost": None,
        },
        30,
    )


class Decision(NamedTuple):
    alert: bool
    at_point: bool
    previous_rule: bool
    historical: bool | None
    outage: bool
    censored: bool


def score(pairs):
    n = len(pairs)
    outages = sum(actual for _, actual in pairs)
    missed = sum(actual and not alert for alert, actual in pairs)
    return {
        "weeks": n,
        "stockout_weeks": outages,
        "missed": missed,
        "miss_rate": ratio(missed, outages),
        "alerts_without_observed_stockout": sum(
            alert and not actual for alert, actual in pairs
        ),
        "stockout_free_fraction": ratio(n - outages, n),
    }


def evaluate(rows):
    stream = iter(parse(rows))
    history = deque(maxlen=30)
    for _ in range(30):
        history.append(next(stream, None))
    if None in history:
        raise ValueError("Incomplete history")
    counts = Counter()
    decisions = []
    excess = Decimal(0)
    with localcontext() as ctx:
        ctx.prec = 48
        while (opening := next(stream, None)) is not None:
            plan = replay(history, opening)
            week = [opening] + [next(stream, None) for _ in range(6)]
            if None in week:
                counts["trailing_days"] = 7 - week.count(None)
                break
            counts["weeks"] += 1
            censored = any(r["stockout"] is not False for r in history)
            counts["potentially_censored_history"] += censored
            history.extend(week)
            if plan is None:
                counts["unavailable_plan"] += 1
            if any(day["stockout"] is None for day in week):
                counts["missing_outcome"] += 1
                continue
            actual = any(day["stockout"] for day in week)
            if plan is None:
                counts["stockout_without_plan"] += actual
                continue
            counts["default_lead"] += opening["lead_days"] is None
            counts["open_orders"] += opening["pending_orders"] > 0
            counts["excess_weeks"] += plan["overstock"]
            excess += Decimal(plan["excess_days"])
            previous_rule = opening["available"] * 30 < Decimal(plan["units_30d"]) * 7
            decisions.append(
                Decision(
                    plan["review_reorder"],
                    plan["at_reorder_point"],
                    previous_rule,
                    opening["prior"],
                    actual,
                    censored,
                )
            )
    if not counts["weeks"]:
        raise ValueError("No complete outcome week")
    paired = [d for d in decisions if d.historical is not None]
    clean = [d for d in decisions if not d.censored]
    return {
        **{
            name: counts[name]
            for name in (
                "weeks",
                "trailing_days",
                "potentially_censored_history",
                "unavailable_plan",
                "missing_outcome",
                "stockout_without_plan",
                "default_lead",
                "open_orders",
                "excess_weeks",
            )
        },
        "mean_excess_days": ratio(excess, len(decisions)),
        "planner": score([(r.alert, r.outage) for r in decisions]),
        "reorder_point_only": score([(r.at_point, r.outage) for r in decisions]),
        "seven_day_rule": score([(r.previous_rule, r.outage) for r in decisions]),
        "uncensored_planner": score([(r.alert, r.outage) for r in clean]),
        "uncensored_seven_day_rule": score(
            [(r.previous_rule, r.outage) for r in clean]
        ),
        "paired_planner": score([(r.alert, r.outage) for r in paired]),
        "paired_historical": score([(r.historical, r.outage) for r in paired]),
    }


def main():
    try:
        rows = csv.reader(sys.stdin, strict=True)
        if tuple(next(rows, ())) != FIELDS:
            raise ValueError("Unexpected header")
        result = evaluate(rows)
    except (ValueError, csv.Error):
        raise SystemExit(
            "Invalid stock evaluation CSV. Check columns, daily observations and dates."
        ) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
