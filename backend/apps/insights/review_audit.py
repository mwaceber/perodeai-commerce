"""Offline scoring of pre-paired, independently labeled feedback. No raw text."""

import csv
import json
import sys
from collections import Counter
from fractions import Fraction

LANGUAGES = ("en", "sw", "mixed")
LABELS = ("positive", "negative", "uncertain")
TOPICS = ("delivery", "price", "service", "quality", "other")
FIELDS = ("language", "reference", "automatic", "reference_topic", "automatic_topic")


def evaluate(rows):
    counts = {lang: Counter() for lang in LANGUAGES}
    for index, row in enumerate(rows, 2):
        if len(row) != 5 or any(
            v not in options
            for v, options in zip(
                row, (LANGUAGES, LABELS, LABELS, TOPICS, TOPICS), strict=True
            )
        ):
            raise ValueError(f"Invalid categorical input at line {index}")
        language, actual, guess, topic, detected = row
        group = counts[language]
        group["cases"] += 1
        group["abstentions"] += guess == "uncertain"
        group["topic_hits"] += topic == detected
        group[actual, guess] += 1

    def rate(n, d):
        return round(n / d, 6) if d else None

    result = {}
    for lang, group in counts.items():
        support = {x: sum(group[x, y] for y in LABELS) for x in LABELS}
        # Score polarity only on decisive human references. Model abstention
        # still contributes a missed case. Require both classes for macro F1.
        macro = None
        if support["positive"] and support["negative"]:
            macro = round(
                float(
                    sum(
                        Fraction(
                            group[label, label],
                            support[label] + sum(group[y, label] for y in LABELS[:2]),
                        )
                        for label in LABELS[:2]
                    )
                ),
                6,
            )
        result[lang] = dict(
            cases=group["cases"],
            support=support,
            macro_f1=macro,
            negative_recall=rate(group["negative", "negative"], support["negative"]),
            abstentions=group["abstentions"],
            abstention_rate=rate(group["abstentions"], group["cases"]),
            topic_accuracy=rate(group["topic_hits"], group["cases"]),
        )
    return result


def main():
    rows = csv.reader(sys.stdin, strict=True)
    try:
        if tuple(next(rows, ())) != FIELDS:
            raise ValueError("Expected only the documented categorical columns")
        result = evaluate(rows)
    except (ValueError, csv.Error):
        raise SystemExit(
            "Invalid review evaluation CSV. Check header, categories and column counts."
        ) from None
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
