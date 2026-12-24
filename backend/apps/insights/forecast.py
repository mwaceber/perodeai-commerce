"""Compare per-SKU forecasts on complete, uncensored local weeks."""

from datetime import date, timedelta
from decimal import Decimal, localcontext

from .metrics import number, ratio

MEASURES = ("units", "revenue")
METHODS = ("previous_week", "weekday_mean_4w")


def predictions(series, index):
    # Every predictor for a seven-day horizon is fixed at the start of that week.
    previous = series[index - 7]
    average = tuple(
        sum(series[index - lag][i] for lag in (7, 14, 21, 28)) / 4 for i in (0, 1)
    )
    return previous, average


def sku_forecast(history, cutoff):
    """Never score a week containing unknown availability or observed stockouts."""
    if len(history) > 364:
        raise ValueError("History exceeds one year")
    end = date.fromisoformat(cutoff)
    start = end - timedelta(days=len(history))
    values = []
    usable = []
    stockouts = unknown = zero_days = 0
    for offset, row in enumerate(history):
        if date.fromisoformat(row["day"]) != start + timedelta(days=offset):
            raise ValueError("Expected consecutive local dates ending yesterday")
        state = row["availability"]
        if state not in ("available", "unknown", "stockout"):
            raise ValueError("Invalid stock state")
        usable.append(state == "available")
        stockouts += state == "stockout"
        unknown += state == "unknown"
        values.append(tuple(number(row[key]) for key in MEASURES))
        zero_days += usable[-1] and values[-1][0] == 0

    with localcontext() as ctx:
        ctx.prec = 48
        n = len(values)
        errors = {key: {method: [] for method in METHODS} for key in MEASURES}
        folds = []
        candidates = max(0, (n - 28) // 7)
        for origin in range(n - candidates * 7, n, 7):
            if not all(usable[origin - 28 : origin + 7]):
                continue
            folds.append(history[origin]["day"])
            for index in range(origin, origin + 7):
                for method, estimates in zip(
                    METHODS, predictions(values, index), strict=True
                ):
                    for i, key in enumerate(MEASURES):
                        errors[key][method].append(abs(estimates[i] - values[index][i]))

        result = {
            "stockout_days": stockouts,
            "unknown_days": unknown,
            "zero_sales_days": zero_days,
            "fold_starts": folds,
            "excluded_folds": candidates - len(folds),
            "evaluation": {},
            "daily": [],
            "withheld": None,
        }
        if n < 7 or not all(usable[-7:]):
            result["withheld"] = "incomplete_week"
        elif not any(units for units, _ in values[-7:]):
            result["withheld"] = "no_recent_sales"

        comparable = n >= 28 and all(usable[-28:])
        for key, methods in errors.items():
            simple, seasonal = (methods[name] for name in METHODS)
            # Keep the weekly baseline on ties, without rolling evidence, or
            # when the last four weeks contain a censored training observation.
            selected = METHODS[int(comparable and sum(seasonal) < sum(simple))]
            selected_errors = methods[selected]
            radius = None
            if len(selected_errors) >= 56:
                radius = sorted(selected_errors)[
                    (9 * len(selected_errors) + 9) // 10 - 1
                ]
            result["evaluation"][key] = {
                "previous_week_mae": ratio(sum(simple), len(simple)),
                "weekday_mean_mae": ratio(sum(seasonal), len(seasonal)),
                "method": None if result["withheld"] else selected,
                "p90_absolute_error": None if radius is None else format(radius, "f"),
            }
        if result["withheld"]:
            return result

        for day in range(7):
            index = n + day
            baseline = values[index - 7]
            seasonal = predictions(values, index)[1] if comparable else (None, None)
            row = {"date": (end + timedelta(days=day)).isoformat()}
            for i, key in enumerate(MEASURES):
                policy = result["evaluation"][key]
                point = baseline[i] if policy["method"] == METHODS[0] else seasonal[i]
                row[key] = format(point, "f")
                row[key + "_baseline"] = format(baseline[i], "f")
                row[key + "_mean"] = (
                    None if seasonal[i] is None else format(seasonal[i], "f")
                )
                if policy["p90_absolute_error"] is not None:
                    width = Decimal(policy["p90_absolute_error"])
                    row[key + "_range"] = [
                        format(max(Decimal(0), point - width), "f"),
                        format(point + width, "f"),
                    ]
            result["daily"].append(row)
        return result
