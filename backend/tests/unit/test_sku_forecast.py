from datetime import date, timedelta
from decimal import Decimal

import pytest

from apps.insights.forecast import sku_forecast

END = date(2026, 1, 4)


def weeks(values):
    return [
        dict(
            day=(END - timedelta(days=len(values) * 7 - i)).isoformat(),
            units=str(values[i // 7]),
            revenue=str(Decimal("0.01") * (i + 1)),
            availability="available",
        )
        for i in range(len(values) * 7)
    ]


def forecast(rows):
    return sku_forecast(rows, END.isoformat())


def test_previous_week_on_ties_and_missing_comparisons():
    for n in (1, 4, 5):
        result = forecast(weeks([3] * n))
        assert result["evaluation"]["units"]["method"] == "previous_week"
        assert result["daily"][0]["date"] == END.isoformat()
        assert result["daily"][-1]["revenue"] == str(Decimal("0.07") * n)
        assert len(result["fold_starts"]) == max(0, n - 4)
        assert "units_range" not in result["daily"][0]


def test_matching_weekday_comparison_and_independent_measures():
    result = forecast(weeks([1, 3] * 6))
    assert len(result["fold_starts"]) == 8
    assert result["evaluation"]["units"] == dict(
        previous_week_mae="2.0000",
        weekday_mean_mae="1.0000",
        method="weekday_mean_4w",
        p90_absolute_error="1",
    )
    assert result["evaluation"]["revenue"]["method"] == "previous_week"
    for point in result["daily"]:
        assert point["units_range"] == ["1", "3"]
        assert point["units"] == "2" and point["units_baseline"] == "3"


def test_stockout_and_unknown_weeks_excluded_without_treating_zero_as_unknown():
    rows = weeks([1, 3] * 6)
    rows[-8]["availability"] = "stockout"
    result = forecast(rows)
    assert result["excluded_folds"] == 2
    assert result["daily"][0]["units_mean"] is None
    assert result["evaluation"]["units"]["method"] == "previous_week"
    rows[-1]["availability"] = "unknown"
    assert forecast(rows)["withheld"] == "incomplete_week"
    assert forecast(weeks([0]))["withheld"] == "no_recent_sales"
    assert forecast(weeks([0]))["zero_sales_days"] == 7
    assert forecast([])["daily"] == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("day", "2020-01-01"),
        ("availability", "missing"),
        ("units", "NaN"),
        ("revenue", "-1"),
    ],
)
def test_invalid_feature(field, value):
    rows = weeks([1])
    rows[-1][field] = value
    with pytest.raises(ValueError):
        forecast(rows)
