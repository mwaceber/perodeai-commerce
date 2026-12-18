import json
from datetime import date, timedelta

import pytest

from apps.insights.metrics import analyze


def report(**features):
    empty = dict(days=[], customers=[], stock=[], channels=[], reviews=[])
    result = analyze(empty | features)
    json.dumps(result, allow_nan=False)
    return result


def history(units):
    return [
        {
            "day": (date(2026, 1, 1) + timedelta(days=i)).isoformat(),
            "units": str(n),
            "revenue": str(n * 100),
            "cost": str(n * 75),
        }
        for i, n in enumerate(units)
    ]


def test_cold_start_and_missing_days_are_explicit():
    empty = report()
    assert empty["demand"]["units_next_7d"] is None
    assert empty["demand"]["backtest"]["mae_units"] is None
    assert "missing uploads" in empty["recommendation"]
    days = history([1] * 7)
    assert report(days=days[:6])["demand"]["revenue_next_7d"] is None
    result = report(days=[days[0], days[-1]])
    assert result["quality"]["gap_days_assumed_zero"] == 5
    assert result["demand"]["units_next_7d"] == "2"
    assert result["demand"]["backtest"]["folds"] == 0
    assert report(days=history([0] * 30))["demand"]["units_next_7d"] is None


def test_weekly_evaluation_uses_prior_weeks_only():
    # Observed totals 7, 14, 42. Predictions for held-out weeks are 7 and 14.
    days = history([1] * 7 + [2] * 7 + [6] * 7)
    first = report(days=days[:14])["demand"]
    assert first["units_next_7d"] == "14"
    assert first["backtest"]["mae_units"] == "7.0000"
    result = report(days=days)["demand"]
    assert result["backtest"] == {
        "folds": 2,
        "mae_units": "17.5000",
        "mae_revenue": "1750.0000",
    }
    assert result["units_next_7d"] == "42"
    assert result["gross_profit"] == "1575"
    assert result["status"] == "exploratory"


def test_bad_features_never_count_twice_or_produce_nonfinite_forecasts():
    with pytest.raises(ValueError, match="Duplicate"):
        report(days=history([1]) * 2)
    with pytest.raises(ValueError, match="numeric"):
        report(days=[history([1])[0] | {"units": "NaN"}])


def test_rfm_separates_unobserved_customers_from_inactive_buyers():
    rows = [
        {"id": i, "frequency": frequency, "recency_days": age, "monetary": str(spend)}
        for i, (frequency, age, spend) in enumerate(
            [(0, None, 0), (1, 60, 250), (1, 2, 5), (2, 59, 10), (4, 7, 500)]
        )
    ]
    customers = report(customers=rows)["customers"]
    assert [r["segment"] for r in customers] == [
        "no_purchase",
        "inactive",
        "first_purchase",
        "repeat",
        "repeat_above_median_spend",
    ]
    assert [r["inactive"] for r in customers] == [None, True, False, False, False]


def test_stock_and_margin_scenarios_handle_short_history_and_missing_costs():
    item = {
        "variant_id": "a",
        "units_30d": "30",
        "available": "6",
        "price": "12.5",
        "unit_cost": "10.125",
    }
    assert report(stock=[item])["stock"][0]["days_of_cover"] is None
    result = report(
        days=history([1] * 30),
        stock=[item, item | {"variant_id": "b", "units_30d": "0", "unit_cost": None}],
    )
    first, second = result["stock"]
    assert first["days_of_cover"] == "6.0000"
    assert first["unit_margin"] == "2.375"
    assert first["unit_margin_at_5pct_higher_price"] == "3.000"
    assert second["review_reorder"] is None and second["unit_margin"] is None
    assert "under seven days" in result["recommendation"]


def test_channel_efficiency_requires_spend_and_consistent_funnel_counts():
    channel = {
        "channel": "web",
        "views": 100,
        "carts": 12,
        "orders": 3,
        "revenue": "90",
        "cost": "60",
        "spend": "20",
    }
    result = report(
        channels=[channel, channel | {"channel": "offline", "views": 0, "spend": "0"}]
    )
    web, offline = result["channels"]
    assert web["cart_to_order_pct"] == "25.0000"
    assert web["roas"] == "4.5000"
    assert web["roi_pct"] == "50.0000"
    assert offline["roi_pct"] is offline["roas"] is offline["cart_to_order_pct"] is None
    assert result["quality"]["inconsistent_funnels"] == 1


def test_sentiment_abstains_on_negation_ambiguity_and_unknown_words():
    reviews = [
        "Nzuri!",
        "MBAYA",
        "Good",
        "broken",
        "si nzuri",
        "isn’t good",
        "good but slow",
        "unknown",
    ]
    summary = report(reviews=reviews)["sentiment"]
    assert summary["positive"] == summary["negative"] == 2
    assert summary["uncertain"] == 4
    assert "unknown" not in json.dumps(summary)
