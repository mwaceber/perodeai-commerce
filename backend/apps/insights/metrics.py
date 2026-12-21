"""Deterministic, read-only baselines for one organization and one currency."""

import re
from datetime import date
from decimal import Decimal, localcontext
from statistics import median

ZERO = Decimal(0)
INACTIVITY_DAYS = 60


def number(value, *, signed=False):
    amount = Decimal(str(value))
    if not amount.is_finite() or (not signed and amount < 0):
        raise ValueError("Invalid numeric feature")
    return amount


def ratio(numerator, denominator):
    return format(Decimal(numerator) / denominator, ".4f") if denominator else None


def demand_baseline(days, quality):
    # The final date anchors the forecast. A missing calendar day counts as zero.
    series = {}
    for row in days:
        day = date.fromisoformat(row["day"]).toordinal()
        if day in series:
            raise ValueError("Duplicate daily aggregate")
        series[day] = (
            number(row["units"]),
            number(row["revenue"], signed=True),
            number(row["cost"], signed=True),
        )

    end = max(series, default=0)
    span = end - min(series, default=1) + 1
    quality["gap_days_assumed_zero"] = span - len(series)
    # Complete adjacent weeks, newest first. Each test window uses only its
    # preceding week. Cap evaluation at 52 held-out weeks.
    weeks = [
        tuple(
            sum(
                (series.get(day, (ZERO, ZERO, ZERO))[i] for day in range(t - 6, t + 1)),
                ZERO,
            )
            for i in (0, 1)
        )
        for t in range(end, end - min(span // 7, 53) * 7, -7)
    ]
    folds = max(0, len(weeks) - 1)

    def mae(i):
        return ratio(
            sum(abs(weeks[j][i] - weeks[j + 1][i]) for j in range(folds)), folds
        )

    enough = bool(weeks and weeks[0][0])
    return {
        "method": "Repeat the previous seven calendar days of recorded sales.",
        "status": "exploratory" if enough else "insufficient_recent_sales",
        "as_of": date.fromordinal(end).isoformat() if series else None,
        "history_days": span,
        "units": format(sum((u for u, _, _ in series.values()), ZERO), "f"),
        "revenue": format(sum((r for _, r, _ in series.values()), ZERO), "f"),
        "gross_profit": format(sum((r - c for _, r, c in series.values()), ZERO), "f"),
        "units_next_7d": format(weeks[0][0], "f") if enough else None,
        "revenue_next_7d": format(weeks[0][1], "f") if enough else None,
        "backtest": {"folds": folds, "mae_units": mae(0), "mae_revenue": mae(1)},
        "caveat": "Sales can understate demand during stockouts or missing uploads. No validated prediction interval.",
    }


def customer_segments(rows):
    amounts = [number(r["monetary"], signed=True) for r in rows if r["frequency"]]
    cutoff = median(amounts) if len(amounts) >= 4 else None
    for row in rows:
        frequency, age = row["frequency"], row["recency_days"]
        if frequency < 0 or (frequency and (age is None or age < 0)):
            raise ValueError("Invalid customer history")
        inactive = age >= INACTIVITY_DAYS if frequency else None
        spend = number(row["monetary"], signed=True) if frequency else ZERO
        if not frequency:
            segment = "no_purchase"
        elif inactive:
            segment = "inactive"
        elif frequency == 1:
            segment = "first_purchase"
        elif cutoff is not None and spend > cutoff:
            segment = "repeat_above_median_spend"
        else:
            segment = "repeat"
        yield {
            "id": str(row["id"]),
            "recency_days": age,
            "frequency": frequency,
            "monetary": format(spend, "f"),
            "segment": segment,
            "inactive": inactive,
        }


def stock_scenario(row, history_days):
    available = number(row["available"])
    units = number(row["units_30d"])
    full_window = history_days >= 30 and units > 0
    price = number(row["price"]) if row["price"] is not None else None
    cost = number(row["unit_cost"]) if row["unit_cost"] is not None else None
    margin = price - cost if price is not None and cost is not None else None
    return {
        "variant_id": str(row["variant_id"]),
        **{
            key: row[key]
            for key in ("product", "variant", "unit_code", "price")
            if key in row
        },
        "available": format(available, "f"),
        "units_30d": format(units, "f"),
        "days_of_cover": ratio(available * 30, units) if full_window else None,
        "review_reorder": available * 30 < units * 7 if full_window else None,
        "price": format(price, "f") if price is not None else None,
        "unit_cost": format(cost, "f") if cost is not None else None,
        "unit_margin": format(margin, "f") if margin is not None else None,
        "unit_margin_at_5pct_higher_price": (
            format(margin + price * Decimal("0.05"), "f")
            if margin is not None
            else None
        ),
    }


def channel_metrics(row, quality):
    views, carts, orders = row["views"], row["carts"], row["orders"]
    revenue = number(row["revenue"], signed=True)
    cost = number(row["cost"], signed=True) if row["cost"] is not None else None
    spend = number(row["spend"]) if row["spend"] is not None else None
    valid = views >= carts >= orders >= 0
    if not valid:
        quality["inconsistent_funnels"] += 1
    return {
        "channel": row["channel"],
        "campaign": row.get("campaign", ""),
        "views": views,
        "carts": carts,
        "orders": orders,
        "revenue": format(revenue, "f"),
        "cost": format(cost, "f") if cost is not None else None,
        "spend": format(spend, "f") if spend is not None else None,
        "view_to_cart_pct": ratio(carts * 100, views) if valid else None,
        "cart_to_order_pct": ratio(orders * 100, carts) if valid else None,
        "roas": ratio(revenue, spend),
        "roi_pct": ratio((revenue - cost - spend) * 100, spend)
        if spend and cost is not None
        else None,
    }


POSITIVE = {
    "good",
    "great",
    "excellent",
    "fast",
    "love",
    "nzuri",
    "bora",
    "haraka",
    "asante",
    "safi",
}
NEGATIVE = {
    "bad",
    "poor",
    "slow",
    "broken",
    "late",
    "mbaya",
    "polepole",
    "imeharibika",
    "ghali",
}
NEGATIVE.update(
    "damaged expensive torn cracked umechelewa imechelewa mbovu imevunjika kuchelewa rude".split()
)
NEGATION = {"not", "never", "no", "isn't", "wasn't", "si", "sio", "siyo", "hakuna"}


def sentiment(reviews):
    counts = {"positive": 0, "negative": 0, "uncertain": 0}
    for review in reviews:
        tokens = set(
            re.findall(r"[a-z]+(?:'[a-z]+)?", review.casefold().replace("’", "'"))
        )
        positive, negative = bool(tokens & POSITIVE), bool(tokens & NEGATIVE)
        if tokens & NEGATION or positive == negative:
            counts["uncertain"] += 1
        else:
            counts["positive" if positive else "negative"] += 1
    return {
        **counts,
        "method": "Unvalidated Swahili/English keywords. Review ambiguous and negative feedback manually.",
    }


def analyze(features):
    from .qualification import qualify

    with localcontext() as context:
        context.prec = 48
        quality = {"inconsistent_funnels": 0}
        demand = demand_baseline(features["days"], quality)
        stock = [
            stock_scenario(row, demand["history_days"]) for row in features["stock"]
        ]
        urgent = sum(row["review_reorder"] is True for row in stock)
        if urgent:
            noun = "variant" if urgent == 1 else "variants"
            recommendation = (
                f"Review {urgent} {noun} with under seven days of cover at the trailing "
                "30-day sales rate. Check supplier lead times before ordering."
            )
        elif any(number(r["available"]) == 0 and number(r["units_30d"]) for r in stock):
            recommendation = "Check stock for recently sold items with no available units. Confirm pending receipts before ordering."
        elif demand["units_next_7d"] is None:
            recommendation = "Record a full week of sales and check for missing uploads before estimating demand."
        else:
            recommendation = (
                "Review stock by product against sales over the last seven days. "
                "Check for stockouts before assuming that pace will continue."
            )
        report = {
            "version": "descriptive-v2",
            "quality": quality,
            "demand": demand,
            "customers": list(customer_segments(features["customers"])),
            "inactivity_threshold_days": INACTIVITY_DAYS,
            "stock": stock,
            "stock_assumptions": "Cover uses the previous 30 days of sales. The 5% price scenario holds unit cost fixed and does not predict demand or change prices.",
            "channels": [channel_metrics(row, quality) for row in features["channels"]],
            "attribution": "Channel totals only. ROI deducts merchandise cost and spend. Event ratios do not prove individual conversion or ad impact.",
            "sentiment": {
                **sentiment(features.get("reviews", [])),
                **features.get("sentiment", {}),
            },
            "recommendation": recommendation,
        }

        return qualify(features, report)


def topic(review):
    words = set(re.findall("[a-z]+", review.casefold()))
    for category, keywords in (
        (
            "delivery",
            "delivery shipping courier late kuchelewa usafirishaji usafiri umechelewa imechelewa",
        ),
        ("price", "expensive price cost ghali bei gharama"),
        (
            "quality",
            "broken damaged quality torn cracked imeharibika ubora mbovu imevunjika",
        ),
        ("service", "service support staff huduma wafanyakazi msaada"),
    ):
        if words.intersection(keywords.split()):
            return category
    return "other"
