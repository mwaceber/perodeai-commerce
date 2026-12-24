import csv
import io
import json
import sys
from datetime import date, timedelta

import pytest

from apps.insights.stock_audit import FIELDS, evaluate, main


def series(days=37):
    return [
        [
            (date(2024, 2, 1) + timedelta(days=i)).isoformat(),
            "EA",
            "8",
            "1",
            "0",
            "10",
            "0",
            "0",
        ]
        for i in range(days)
    ]


def test_rolling_decisions_use_only_the_previous_thirty_days():
    rows = series(46)
    rows[30][6] = "1"
    rows[36][4] = "1"
    rows[37][2] = "100"
    rows[37][5] = ""
    rows[37][7] = ""
    result = evaluate(rows)
    assert result["weeks"] == 2 and result["trailing_days"] == 2
    assert result["open_orders"] == result["default_lead"] == 1
    assert result["potentially_censored_history"] == 1
    assert result["planner"] == dict(
        weeks=2,
        stockout_weeks=1,
        missed=0,
        miss_rate="0.0000",
        alerts_without_observed_stockout=0,
        stockout_free_fraction="0.5000",
    )
    assert result["seven_day_rule"]["missed"] == 1
    assert result["uncensored_planner"]["weeks"] == 1
    assert result["uncensored_seven_day_rule"]["missed"] == 1
    assert (
        result["paired_planner"]["weeks"] == result["paired_historical"]["weeks"] == 1
    )
    assert result["paired_historical"]["miss_rate"] == "1.0000"
    assert result["paired_planner"]["missed"] == 0
    assert result["mean_excess_days"] == "20.0000" and result["excess_weeks"] == 1
    # Sales and lead time after the decision cannot alter that week's alert.
    rows[30][2] = "20"
    rows[30][3] = "700"
    rows[31][5] = "180"
    assert evaluate(rows[:37])["planner"]["missed"] == 1


def test_unknown_and_no_sales_do_not_turn_into_successes():
    for index, column, value in [(0, 3, ""), (30, 2, ""), (36, 4, "")]:
        rows = series()
        rows[31][4] = "1"
        rows[index][column] = value
        result = evaluate(rows)
        assert result["planner"]["weeks"] == result["paired_historical"]["weeks"] == 0
        assert result["planner"]["miss_rate"] is result["mean_excess_days"] is None
        assert result["stockout_without_plan"] == int(index != 36)
        assert result["missing_outcome"] == int(index == 36)
    rows = series()
    for row in rows[:30]:
        row[3] = "0"
    assert evaluate(rows)["unavailable_plan"] == 1


def test_fractional_units_and_rounded_display_do_not_move_the_threshold():
    rows = series()
    for row in rows:
        row[1] = "KG"
        row[3] = "0.250000"
    rows[30][2] = "2.500001"
    assert evaluate(rows)["planner"]["alerts_without_observed_stockout"] == 0
    rows[30][2] = "2.500000"
    result = evaluate(rows)
    assert result["planner"]["alerts_without_observed_stockout"] == 1
    assert result["planner"]["miss_rate"] is None


@pytest.mark.parametrize(
    ("column", "value"),
    [
        (0, "2024-02-01"),
        (1, "KG"),
        (2, "NaN"),
        (3, "-1"),
        (4, "yes"),
        (5, "0"),
        (6, ""),
        (7, "2"),
    ],
)
def test_rejects_invalid_observations_even_in_partial_weeks(column, value):
    rows = series(38)
    rows[-1][column] = value
    with pytest.raises(ValueError):
        evaluate(rows)


def test_cli_accepts_only_fixed_columns_and_emits_no_row_data(monkeypatch, capsys):
    def run(rows):
        data = io.StringIO()
        csv.writer(data).writerows(rows)
        data.seek(0)
        monkeypatch.setattr(sys, "stdin", data)
        main()

    run([FIELDS, *series()])
    output = capsys.readouterr().out
    assert json.loads(output)["planner"]["weeks"] == 1
    assert "2024" not in output
    for rows in [
        [FIELDS, *series(36)],
        [(*FIELDS, "private"), *series()],
        [FIELDS, *series(), ["private"]],
    ]:
        with pytest.raises(SystemExit) as exc:
            run(rows)
        assert "private" not in str(exc.value)
        assert not capsys.readouterr().out


def test_weekly_warning_and_supplier_threshold_cover_different_stockouts():
    rows = series(58)
    for i, row in enumerate(rows):
        row[2] = str({30: 8, 37: 100, 44: 3, 51: 12}.get(i, 35))
        row[4] = str(int(i in (36, 49, 57)))
        row[5] = str({30: 10, 37: "", 44: 2, 51: 12}.get(i, 7))
        row[6] = str(int(i == 30))
        row[7] = str({30: 0, 44: 1, 51: 1}.get(i, ""))
    result = evaluate(rows)
    assert result["planner"]["stockout_weeks"] == 3
    assert result["planner"]["missed"] == 0
    assert result["reorder_point_only"]["missed"] == 1
    assert result["seven_day_rule"]["missed"] == 2
    assert result["paired_historical"]["missed"] == 1
    assert result["mean_excess_days"] == "10.0000"
