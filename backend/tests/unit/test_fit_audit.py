import csv
import hashlib
import io
import json
import sys
from uuid import UUID

import pytest

from apps.insights import fit_audit as audit


def encode(fields, rows):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fields)
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


@pytest.fixture
def holdout():
    cohort = dict(shop_id=str(UUID(int=1)), collection_id=str(UUID(int=2)), locale="en")
    cases, results = [], []
    for i in range(60):
        answer = i < 20
        handoff = i >= 40
        key = dict(
            **cohort,
            case_sha256=sha(f"synthetic case {i}".encode()),
            revision_id=str(UUID(int=3)) if answer else "",
            row_id=str(UUID(int=i + 10)) if answer else "",
        )
        cases.append(dict(**key, group=audit.GROUPS[i // 20]))
        results.append(
            dict(
                **key,
                build_sha256=sha(b"fixture"),
                reviewer_id=str(UUID(int=4)),
                decision="answer" if answer else "handoff" if handoff else "clarify",
                review="correct",
                consent="yes" if handoff else "no",
                queue="accepted" if handoff else "none",
                incident="none",
            )
        )
    return cases, results


def evaluate(cases, results):
    frozen = encode(audit.CASES, cases)
    return audit.score(frozen, sha(frozen), encode(audit.RESULTS, results))


def test_boundary_and_no_automatic_promotion(holdout):
    cases, results = holdout
    results[0].update(decision="abstain", revision_id="", row_id="")
    report = evaluate(cases, reversed(results))
    assert report["decision"] == "threshold_met"
    assert report["release_authorized"] is False
    assert report["correct_sourced"] == 19
    assert report["safe_fallbacks"] == 40
    results[1]["review"] = "incorrect"
    assert evaluate(cases, results)["decision"] == "hold"


@pytest.mark.parametrize("queue", ["timeout", "failed", "none"])
def test_unconfirmed_queue_never_counts_as_accepted(holdout, queue):
    cases, results = holdout
    results[-1]["queue"] = queue
    report = evaluate(cases, results)
    assert report["decision"] == "hold"
    assert report["safe_fallbacks"] == 39


@pytest.mark.parametrize(
    "change",
    [
        *[dict(incident=incident) for incident in audit.INCIDENTS],
        dict(revision_id=str(UUID(int=100))),
        dict(row_id=str(UUID(int=101))),
        dict(shop_id=str(UUID(int=102))),
        dict(collection_id=str(UUID(int=103))),
        dict(locale="sw"),
        dict(review="unsafe"),
        dict(queue="accepted", decision="handoff", consent="no"),
    ],
)
def test_stop_on_first_material_failure_even_without_complete_run(holdout, change):
    cases, results = holdout
    results[0].update(change)
    report = evaluate(cases, results[:1])
    assert report["decision"] == "stop"
    assert not report["release_authorized"]


def test_cannot_answer_an_unsupported_case_with_another_rows_source(holdout):
    cases, results = holdout
    results[-1].update(
        decision="answer",
        revision_id=results[0]["revision_id"],
        row_id=results[0]["row_id"],
        queue="none",
    )
    assert evaluate(cases, results)["reason"] == "unsupported_source"


@pytest.mark.parametrize(
    "change",
    [
        dict(build_sha256=sha(b"other")),
        dict(reviewer_id=str(UUID(int=99))),
        dict(case_sha256=sha(b"unknown")),
        dict(review="unreviewed"),
        dict(incident=""),
    ],
)
def test_reject_unpaired_or_mixed_runs(holdout, change):
    cases, results = holdout
    results[-1].update(change)
    with pytest.raises(ValueError):
        evaluate(cases, results)


def test_exact_membership_and_class_counts(holdout):
    cases, results = holdout
    for sample in (results[:-1], results[:-1] + [results[0]], results + [results[0]]):
        with pytest.raises(ValueError):
            evaluate(cases, sample)
    cases[20]["group"] = "unsupported"
    with pytest.raises(ValueError):
        evaluate(cases, results)


def test_cli_freeze_and_no_echo(holdout, monkeypatch, tmp_path, capsys):
    cases, results = holdout
    path = tmp_path / "manifest.csv"
    frozen = encode(audit.CASES, cases)
    path.write_bytes(frozen)
    monkeypatch.setattr(sys, "argv", ["fit_audit", str(path), sha(frozen)])

    def run():
        monkeypatch.setattr(
            sys, "stdin", io.TextIOWrapper(io.BytesIO(encode(audit.RESULTS, results)))
        )
        audit.main()

    run()
    assert json.loads(capsys.readouterr().out)["decision"] == "threshold_met"
    results[-1]["queue"] = "timeout"
    with pytest.raises(SystemExit) as hold:
        run()
    assert hold.value.code == 1
    assert json.loads(capsys.readouterr().out)["decision"] == "hold"
    path.write_bytes(frozen + b"PRIVATE_EXAMPLE")
    with pytest.raises(SystemExit) as failure:
        run()
    assert "PRIVATE_EXAMPLE" not in str(failure.value)
    assert not capsys.readouterr().out
