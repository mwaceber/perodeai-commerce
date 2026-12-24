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


def test_seasonality_compares_identical_out_of_time_folds():
    weekly = [2, 1, 1, 1, 1, 1, 7]
    series = history(weekly * 5)
    model = report(days=series)["demand"]["seasonal"]
    assert model["folds"] == 1
    assert [int(d["units"]) for d in model["daily"]] == weekly
    assert model["evaluation"]["revenue"]["daily_mae"] == "0.0000"
    shifted = report(days=history(weekly * 4 + [n + 1 for n in weekly]))["demand"][
        "seasonal"
    ]
    assert shifted["evaluation"]["units"] == {
        "daily_mae": "1.0000",
        "previous_week_mae": "1.0000",
        "beats_previous_week": False,
    }
    assert report(days=series[:27])["demand"]["seasonal"]["daily"] == []


def test_retention_holdout_and_tied_peer_ranks():
    rows = [
        dict(
            id=i,
            frequency=4,
            monetary="500",
            recency_days=16,
            age=16,
            n=3,
            span=20,
            past_n=3,
            prior_age=2,
        )
        for i in range(5)
    ]
    result = report(
        customers=rows, holdout=[[16, 20, 3, 0], [15, 20, 3, 1], [1, 20, 3, 0]]
    )
    assert result["retention_holdout"]["precision"] == "0.5000"
    assert result["retention_holdout"]["recall"] == "0.5000"
    assert {x["rfm"] for x in result["customers"]} == {"333"}
    assert result["customers"][0]["overdue_index"] == 80
    assert result["customers"][0]["intervention"] == "check_service"
    assert result["customers"][0]["previous_activity"] == "active"


def test_stock_policy_contribution_and_anonymous_paths():
    item = {
        "variant_id": "v",
        "price": "10",
        "unit_cost": "8",
        "unit_code": "EA",
        "units_30d": "30",
        "available": "2",
        "squares": "60",
        "lead_days": 4,
        "deliveries": 2,
    }
    campaign = {
        "campaign": "JUNE",
        "channel": "web",
        "views": 100,
        "carts": 12,
        "orders": 10,
        "revenue": "100",
        "cost": "70",
        "spend": "50",
    }
    result = report(
        stock=[item],
        days=history([1] * 30),
        channels=[campaign],
        journeys=[
            {"campaign": "JUNE", "started": 4, "progressed": 3, "out_of_order": 1}
        ],
    )
    stock = result["stock"][0]
    assert (
        stock["safety_stock"],
        stock["reorder_point"],
        stock["suggested_units"],
    ) == ("2", "6", "11")
    assert stock["stockout_in_days"] == 2
    assert stock["price_scenarios"][0]["volume_pct_to_keep_profit"] == "133.3333"
    row = result["channels"][0]
    assert row["contribution"] == "-20" and row["budget_review"] == "review_loss"
    assert row["bottleneck"] == "discovery"
    assert result["journeys"][0]["progress_pct"] == "75.0000"
    assert result["quality"]["out_of_order_carts"] == 1


def test_monitoring_never_promotes_unvalidated_features():
    checks = report()["qualification"]
    assert len({r["product"] for r in checks["checks"]}) == 9
    assert not checks["validated"] and not checks["automatic_actions"]
    assert all(c["count"] == 0 and c["fallback"] for c in checks["checks"])


@pytest.mark.parametrize(
    "text,label,category",
    [
        ("Huduma nzuri", "positive", "service"),
        ("Service is excellent", "positive", "service"),
        ("Bidhaa imevunjika", "negative", "quality"),
        ("Parcel arrived broken", "negative", "quality"),
        ("Usafirishaji umechelewa", "negative", "delivery"),
        ("Delivery is late", "negative", "delivery"),
        ("Bei ghali", "negative", "price"),
        ("Expensive", "negative", "price"),
        ("Not good", "uncertain", "other"),
        ("Si nzuri", "uncertain", "other"),
    ],
)
def test_two_language_synthetic_review_examples(text, label, category):
    from apps.insights.metrics import sentiment, topic

    assert sentiment([text])[label] == 1
    assert topic(text) == category


def test_demand_range_drift_and_forward_coverage():
    prior = history([1] * 84)
    initial = report(days=prior)["demand"]["seasonal"]
    assert initial["daily"][0]["units_range"] == ["1", "1"]
    assert initial["monitoring"]["units"]["coverage"] is None
    shock = history([1] * 84 + [8] * 7)
    watch = report(days=shock)["demand"]["seasonal"]["monitoring"]["units"]
    assert watch["tested_days"] == 7 and watch["coverage"] == "0.0000"
    assert watch["drift_review"]
    del shock[1]
    assert "units_range" not in report(days=shock)["demand"]["seasonal"]["daily"][0]


def test_interval_boundary_prevalence_and_sparse_cohorts():
    rows = [
        dict(
            id=i,
            frequency=4,
            monetary="90",
            recency_days=age,
            n=n,
            age=age or 15,
            span=20,
            past_n=3,
            prior_age=62,
        )
        for i, (age, n) in enumerate([(15, 3), (14, 3), (0, 3), (65, 2)])
    ]
    result = report(
        date="2026-03-01",
        customers=rows,
        holdout=[[15, 20, 3, 0], [10, 20, 3, 1], [1, 30, 4, 0]],
    )
    first, second, today, sparse = result["customers"]
    assert (
        first["last_visit"] == "2026-02-14" and first["mean_interval_days"] == "10.0000"
    )
    assert first["previous_activity"] == "inactive" and not first["inactive"]
    assert first["overdue_index"] == 75 and first["intervention"] == "check_service"
    assert second["overdue_index"] == 70 and second["intervention"] == "observe"
    assert today["overdue_index"] == 0
    assert (
        sparse["overdue_index"] is sparse["mean_interval_days"] is None
        and sparse["inactive"]
    )
    metrics = result["retention_holdout"]
    assert metrics["base_rate"] == "0.6667" and metrics["recall"] == "0.5000"
    assert metrics["cohorts"]["three"]["base_rate"] == "0.5000"
    assert metrics["cohorts"]["three"]["precision"] == "1.0000"
    assert metrics["cohorts"]["four_plus"]["precision"] is None
    assert metrics["cohorts"]["four_plus"]["recall"] == "0.0000"


def test_tied_rank_and_return_reclassification_are_order_independent():
    rows = [
        dict(id=i, frequency=2, monetary=str(value), recency_days=1)
        for i, value in enumerate([10, 20, 20, 40, 50])
    ]
    before = report(customers=rows)["customers"]
    assert [c["rfm"] for c in before] == ["331", "333", "333", "334", "335"]
    assert before[-1]["segment"] == "repeat_above_median_spend"
    rows[-1]["monetary"] = "5"
    after = report(customers=rows[::-1])["customers"]
    assert after[0]["rfm"] == "331" and after[0]["segment"] == "repeat"
    assert after[1]["rfm"] == "335"
    assert after[2]["rfm"] == after[3]["rfm"]
    assert all(c["rfm"] is None for c in report(customers=rows[:4])["customers"])


def test_planning_suppresses_immature_skus_and_pending_orders():
    item = dict(
        variant_id="x",
        unit_code="EA",
        units_30d="30",
        squares="30",
        available="1",
        price=None,
        unit_cost=None,
    )
    immature, pending, excess = report(
        days=history([1] * 45),
        stock=[
            item | {"observed_days": 29},
            item
            | {
                "observed_days": 30,
                "pending_orders": 1,
                "pending_units": "20",
                "late_units": "20",
            },
            item | {"observed_days": 30, "available": "90"},
        ],
    )["stock"]
    assert (
        immature["velocity"]
        is immature["days_of_cover"]
        is immature["suggested_units"]
        is None
    )
    assert (
        pending["velocity"] == "1.0000"
        and pending["lead_days"] == 7
        and pending["lead_observations"] == 0
    )
    assert pending["review_reorder"] and pending["suggested_units"] is None
    assert pending["late_units"] == "20"
    assert excess["overstock"] and excess["excess_days"] == "30.0000"


def test_channel_denominators_and_incompatible_currency_hold():
    base = dict(
        channel="web",
        campaign="TEST",
        views=40,
        carts=20,
        requested=15,
        orders=10,
        accepted=10,
        revenue="1200",
        cost="500",
        spend="300",
    )
    good, bad, conflict = report(
        channels=[base, base | {"requested": 21}, base | {"currency_conflicts": 1}]
    )["channels"]
    assert (
        good["cart_to_request_pct"] == "75.0000"
        and good["request_to_sale_pct"] == "66.6667"
    )
    assert good["contribution"] == "400"
    assert (
        bad["budget_review"] == "collect_evidence"
        and bad["cart_to_request_pct"] is None
    )
    assert conflict["roi_pct"] is conflict["contribution"] is conflict["roas"] is None
    assert conflict["budget_review"] == "verify_cost_and_spend"


def test_replenishment_alert_uses_supplier_lead_buffer_and_inclusive_threshold():
    item = dict(
        variant_id="x",
        unit_code="EA",
        available="9",
        observed_days=30,
        units_30d="30",
        squares="30",
        price=None,
        unit_cost=None,
        deliveries=2,
    )
    result = report(
        stock=[
            item | {"lead_days": 9, "pending_orders": 1},
            item | {"lead_days": 8},
            item | {"lead_days": 6, "squares": "60"},
            item | {"lead_days": 2, "available": "5"},
        ]
    )
    assert [r["at_reorder_point"] for r in result["stock"]] == [
        True,
        False,
        True,
        False,
    ]
    assert [r["review_reorder"] for r in result["stock"]] == [True, False, True, True]
    assert [r["suggested_units"] for r in result["stock"]] == [None, "0", "7", "0"]
    assert "Review 3 variants" in result["recommendation"]


def test_buyer_movement_recalculates_each_period_without_future_peers():
    prior = [
        dict(id=i, frequency=2, monetary=str(v), recency_days=1)
        for i, v in enumerate([10, 20, 20, 40, 50])
    ]
    current = [r | {"recency_days": 61} for r in prior]
    current[4].update(monetary="5", frequency=3, recency_days=1)
    current.append(dict(id=6, frequency=1, monetary="100", recency_days=1))
    result = report(
        customers=current[::-1], prior_customers=prior, buyer_cutoff="2026-01-01"
    )
    rows = {r["id"]: r for r in result["customers"]}
    assert rows["6"]["previous"] is None
    assert rows["4"]["previous"]["rfm"] == "335"
    assert rows["4"]["rfm"][-1] == "1"
    assert rows["4"]["previous"]["segment"] == "repeat_above_median_spend"
    assert rows["4"]["segment"] == "repeat"
    assert rows["0"]["previous_activity"] == "active" and rows["0"]["inactive"]
    movement = result["buyer_movement"]
    assert movement["previous_buyers"] == 5 and movement["current_buyers"] == 6
    assert sum(g["count"] for g in movement["groups"]) == 6
    assert {"previous": "repeat", "current": "inactive", "count": 3} in movement[
        "groups"
    ]


def test_sparse_prior_peers_and_unpurchased_records_are_distinct_from_new():
    rows = [dict(id=i, frequency=1, monetary="20", recency_days=0) for i in range(6)]
    prior = rows[:4] + [dict(id=4, frequency=0, monetary="0", recency_days=None)]
    result = report(customers=rows, prior_customers=prior, buyer_cutoff="2026-01-01")
    customers = result["customers"]
    assert all(r["rfm"] == "333" for r in customers)
    assert all(r["previous"]["rfm"] is None for r in customers[:5])
    assert customers[4]["previous"]["segment"] == "no_purchase"
    assert customers[5]["previous"] is None
