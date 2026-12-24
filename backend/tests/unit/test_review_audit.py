from io import StringIO

import pytest

from apps.insights.review_audit import evaluate, main


def test_independent_polarity_metrics_abstention_and_missing_classes():
    result = evaluate(
        [
            ("sw", "negative", "negative", "delivery", "service"),
            ("sw", "negative", "uncertain", "quality", "quality"),
            ("sw", "positive", "positive", "price", "price"),
            ("sw", "uncertain", "positive", "service", "service"),
            ("en", "positive", "negative", "other", "other"),
        ]
    )
    assert result["sw"]["macro_f1"] == 0.833333
    assert result["sw"]["negative_recall"] == 0.5
    assert result["sw"]["abstention_rate"] == 0.25
    assert result["sw"]["topic_accuracy"] == 0.75
    assert result["en"]["negative_recall"] is result["en"]["macro_f1"] is None
    assert result["mixed"]["cases"] == 0 and result["mixed"]["topic_accuracy"] is None


def test_score_rejects_excerpts_without_echo(monkeypatch, capsys):
    monkeypatch.setattr(
        "sys.stdin",
        StringIO(
            "language,reference,automatic,reference_topic,automatic_topic\nen,PRIVATE_EXAMPLE,positive,other,other\n"
        ),
    )
    with pytest.raises(SystemExit) as error:
        main()
    assert "PRIVATE_EXAMPLE" not in str(error.value) and not capsys.readouterr().out
