"""Tenant-local decision support. No training across organizations or automatic actions."""

from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from .metrics import customer_segments, number, ratio

D = Decimal


def residual_watch(errors):
    """Calibrate each test week on earlier weeks only. This is a descriptive band."""
    if len(errors) < 56:
        return None

    def width(previous):
        return sorted(previous)[(9 * len(previous) + 9) // 10 - 1]

    covered = 0
    for start in range(56, len(errors), 7):
        radius = width(errors[:start])
        covered += sum(e <= radius for e in errors[start : start + 7])
    return {
        "p90_error": str(width(errors)),
        "coverage": ratio(covered, len(errors) - 56),
        "tested_days": len(errors) - 56,
        "recent_mae": ratio(sum(errors[-28:]), 28),
        "prior_mae": ratio(sum(errors[-56:-28]), 28),
        "drift_review": sum(errors[-28:]) > 2 * sum(errors[-56:-28]),
    }


def seasonal(days):
    """Four observations of each weekday, compared to the previous week on the same folds."""
    values = {
        date.fromisoformat(d["day"]).toordinal(): (
            number(d["units"]),
            number(d["revenue"], signed=True),
        )
        for d in days
    }
    result = {"method": "weekday_mean_4w", "daily": [], "folds": 0, "evaluation": {}}
    if not values or max(values) - min(values) < 27:
        return result
    end = max(values)

    def observed(day, i):
        return values.get(day, (D(0), D(0)))[i]

    def predict(day, i):
        return sum(observed(day - 7 * k, i) for k in range(1, 5)) / 4

    if any(observed(day, 0) > 0 for day in range(end - 6, end + 1)):
        result["daily"] = [
            {
                "date": date.fromordinal(day).isoformat(),
                "units": format(predict(day, 0), "f"),
                "revenue": format(predict(day, 1), "f"),
            }
            for day in range(end + 1, end + 8)
        ]
    folds = min(48, (end - min(values) + 1 - 28) // 7)
    result["folds"] = folds
    result["monitoring"] = {}
    for i, label in enumerate(("units", "revenue")):
        errors = []
        baseline = []
        for day in range(end - folds * 7 + 1, end + 1):
            errors.append(abs(observed(day, i) - predict(day, i)))
            baseline.append(abs(observed(day, i) - observed(day - 7, i)))
        watch = residual_watch(errors)
        result["monitoring"][label] = watch
        if watch and result["daily"] and len(values) == end - min(values) + 1:
            radius = D(watch["p90_error"])
            for row in result["daily"]:
                point = D(row[label])
                row[label + "_range"] = [
                    str(max(D(0), point - radius)),
                    str(point + radius),
                ]
        result["evaluation"][label] = {
            "daily_mae": ratio(sum(errors), len(errors)),
            "previous_week_mae": ratio(sum(baseline), len(errors)),
            "beats_previous_week": sum(errors) < sum(baseline) if errors else None,
        }
    return result


def late_score(age, span, n):
    # Index, not a probability. At 1.5 times the typical interval, flag for review.
    if n < 3 or not span or age is None:
        return None
    return min(100, age * (n - 1) * 50 // span)


def holdout_metrics(rows):
    # At the historical cutoff, use only preceding visits to predict no visit in 60 days.
    flagged = correct = lost = 0
    for age, span, n, subsequent in rows:
        positive = late_score(age, span, n) >= 75
        flagged += positive
        lost += subsequent == 0
        correct += positive and subsequent == 0
    return {
        "eligible": len(rows),
        "flagged": flagged,
        "inactive": lost,
        "precision": ratio(correct, flagged),
        "recall": ratio(correct, lost),
        "base_rate": ratio(lost, len(rows)),
        "window_days": 60,
    }


def churn_holdout(rows):
    # Cohorts depend exclusively on distinct visit days before the cutoff.
    return holdout_metrics(rows) | {
        "cohorts": {
            "three": holdout_metrics([r for r in rows if r[2] == 3]),
            "four_plus": holdout_metrics([r for r in rows if r[2] >= 4]),
        }
    }


def rank_buyers(customers):
    """Rank only buyers present at this cutoff. Equal values share a midpoint."""

    def values(c):
        return (-c["recency_days"], c["frequency"], number(c["monetary"], signed=True))

    active = [values(c) for c in customers if c["frequency"]]
    columns = [sorted(column) for column in zip(*active, strict=True)]

    def rank(column, value):
        midpoint = bisect_left(column, value) + bisect_right(column, value)
        return str(min(5, 1 + 5 * midpoint // (2 * len(column))))

    for c in customers:
        c["rfm"] = None
        if len(active) >= 5 and c["frequency"]:
            c["rfm"] = "".join(
                rank(column, value)
                for column, value in zip(columns, values(c), strict=True)
            )


def buyer_movement(features, customers):
    prior = list(customer_segments(features["prior_customers"]))
    rank_buyers(prior)
    by_id = {r["id"]: r for r in prior}
    changes = Counter()
    for c in customers:
        old = by_id.get(c["id"])
        c["previous"] = old
        c["previous_activity"] = None
        if old and old["frequency"]:
            c["previous_activity"] = "inactive" if old["inactive"] else "active"
        changes[old["segment"] if old else "new_record", c["segment"]] += 1
    return dict(
        cutoff=features["buyer_cutoff"],
        previous_buyers=sum(bool(c["frequency"]) for c in prior),
        current_buyers=sum(bool(c["frequency"]) for c in customers),
        groups=[
            dict(previous=a, current=b, count=n)
            for (a, b), n in sorted(changes.items())
        ],
    )


def retention(rows, customers, today):
    rank_buyers(customers)
    for row, c in zip(rows, customers, strict=True):
        score = late_score(row.get("age"), row.get("span"), row.get("n", 0))
        if c["recency_days"] == 0 and score is not None:
            score = 0
        visits = row.get("n", 0)
        age = c["recency_days"]
        last = None
        if today and age is not None:
            last = (date.fromisoformat(today) - timedelta(days=age)).isoformat()
        c.update(
            overdue_index=score,
            visit_days=visits,
            last_visit=last,
            mean_interval_days=ratio(row["span"], visits - 1) if visits >= 3 else None,
            previous_activity=None,
        )
        if row.get("past_n"):
            c["previous_activity"] = "inactive" if row["prior_age"] >= 60 else "active"
        if score is not None and score >= 75:
            c["intervention"] = "check_service"
        elif c["inactive"]:
            c["intervention"] = "review_winback"
        elif c["frequency"] == 1:
            c["intervention"] = "first_purchase_followup"
        elif c["rfm"] and min(map(int, c["rfm"])) >= 4:
            c["intervention"] = "thank_repeat_buyer"
        else:
            c["intervention"] = "observe"


def inventory(row, stock):
    lead = row.get("lead_days") or 7
    units = number(stock["units_30d"])
    available = number(stock["available"])
    stock.update(
        lead_days=lead,
        lead_observations=row.get("deliveries", 0),
        safety_stock=None,
        reorder_point=None,
        at_reorder_point=None,
        suggested_units=None,
        excess_days=None,
        stockout_in_days=None,
        overstock=None,
    )
    price, cost = stock["price"], stock["unit_cost"]
    stock["price_scenarios"] = []
    if price is not None and cost is not None:
        margin = number(price) - number(cost)
        for percent in (-5, 5):
            new_price = number(price) * (100 + percent) / 100
            new_margin = new_price - number(cost)
            stock["price_scenarios"].append(
                {
                    "change_pct": percent,
                    "price": format(new_price, "f"),
                    "margin": format(new_margin, "f"),
                    "volume_pct_to_keep_profit": ratio(margin * 100, new_margin)
                    if new_margin > 0 and margin > 0
                    else None,
                }
            )
    if not units or stock["days_of_cover"] is None or not row.get("squares"):
        return
    rate = units / 30
    variance = max(D(0), number(row["squares"]) / 30 - rate**2)
    tick = D(1) if stock.get("unit_code") in ("EA", "DOZ") else D("0.000001")

    def up(value):
        return value.quantize(tick, rounding=ROUND_CEILING)

    safety = up((variance * lead).sqrt())
    point = up(rate * lead + safety)
    limit = rate * max(60, lead + 14) + safety
    # An open order can be late, partial or intended for a different site.
    # Suppress a new order size until someone checks the inbound quantities.
    suggested = (
        up(rate * (lead + 7) + safety - available) if available <= point else D(0)
    )
    stock.update(
        safety_stock=str(safety),
        reorder_point=str(point),
        at_reorder_point=available <= point,
        # A short lead time must not hide a risk before the next weekly review.
        review_reorder=stock["review_reorder"] or available <= point,
        suggested_units=None if stock["pending_orders"] else str(max(D(0), suggested)),
        excess_days=ratio(max(D(0), available - limit), rate),
        stockout_in_days=int(available / rate),
        overstock=available > limit,
    )


def marketing(channels):
    for row in channels:
        revenue = number(row["revenue"], signed=True)
        spend = number(row["spend"]) if row["spend"] is not None else None
        gross = (
            revenue - number(row["cost"], signed=True)
            if row["cost"] is not None
            else None
        )
        row["gross_profit"] = str(gross) if gross is not None else None
        row["contribution"] = (
            str(gross - spend) if gross is not None and spend is not None else None
        )
        row["spend_per_order"] = (
            ratio(spend, row["orders"]) if spend is not None else None
        )
        row["bottleneck"] = None
        if row["view_to_cart_pct"] is not None:
            if not row["carts"]:
                row["bottleneck"] = "discovery"
            elif row["orders"] < row["views"]:
                row["bottleneck"] = (
                    "discovery"
                    if row["carts"] ** 2 < row["orders"] * row["views"]
                    else "checkout"
                )
        if row["roi_pct"] is None:
            action = "verify_cost_and_spend"
        elif row["orders"] < 10 or row["view_to_cart_pct"] is None:
            action = "collect_evidence"
        else:
            action = "review_loss" if D(row["roi_pct"]) < 0 else "test_small_increment"
        row["budget_review"] = action


def qualify(features, report):
    customers, stock, channels = (
        report["customers"],
        report["stock"],
        report["channels"],
    )
    model = seasonal(features["days"])
    report["demand"]["seasonal"] = model
    retention(features["customers"], customers, features.get("date"))
    if "prior_customers" in features:
        report["buyer_movement"] = buyer_movement(features, customers)
    validation = churn_holdout(features.get("holdout", []))
    report["retention_holdout"] = validation
    marketing(channels)
    journeys = features.get("journeys", [])
    report["journeys"] = [
        {**r, "progress_pct": ratio(r["progressed"] * 100, r["started"])}
        for r in journeys
    ]
    feedback = report["sentiment"]
    feedback["topics"] = features.get("topics", [])
    reviews = sum(feedback[key] for key in ("positive", "negative", "uncertain"))
    feedback["abstention_pct"] = ratio(feedback["uncertain"] * 100, reviews)
    report["quality"].update(
        out_of_order_carts=sum(r["out_of_order"] for r in journeys),
        unlinked_orders=sum(
            r["orders"] for r in channels if r["channel"] == "unattributed"
        ),
        stock_without_lead=sum(not r["lead_observations"] for r in stock),
    )
    # Monitor observable evidence independently from predictive qualification.
    checks = [
        ("forecast", "backtest_weeks", model["folds"], "check_uploads"),
        (
            "retention",
            "held_out_customers",
            validation["eligible"],
            "review_inactivity",
        ),
        (
            "segments",
            "scored_buyers",
            sum(c["rfm"] is not None for c in customers),
            "use_purchase_counts",
        ),
        (
            "marketing",
            "campaigns_with_roi",
            sum(bool(c["campaign"]) and c["roi_pct"] is not None for c in channels),
            "check_attribution",
        ),
        (
            "inventory",
            "reorder_scenarios",
            sum(r["suggested_units"] is not None for r in stock),
            "count_stock",
        ),
        (
            "behavior",
            "consented_views",
            sum(r["started"] for r in journeys),
            "inspect_order_flow",
        ),
        (
            "sentiment",
            "classified_reviews",
            reviews - feedback["uncertain"],
            "manual_review",
        ),
        (
            "channels",
            "known_contribution",
            sum(r["contribution"] is not None for r in channels),
            "check_spend",
        ),
        (
            "assistant",
            "priced_available_items",
            sum(r["price"] is not None and D(r["available"]) > 0 for r in stock),
            "search_catalogue",
        ),
    ]
    report["qualification"] = {
        "version": "local-2",
        "validated": False,
        "automatic_actions": False,
        "checks": [
            dict(product=name, metric=metric, count=n, fallback=fallback)
            for name, metric, n, fallback in checks
        ],
    }
    return report
