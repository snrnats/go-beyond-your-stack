import pytest

from evals.metrics import (
    METRICS,
    by_category,
    by_question,
    constant_grader_accuracy,
    percentiles,
    tally,
    value,
    wrong_criteria,
)
from tests.unit.evals.factories import row

BY_NAME = {metric.name: metric for metric in METRICS}


def no_price(_row):
    return None


def metric(name, rows, price=no_price):
    return value(BY_NAME[name], tally(rows, price))


ROWS = [
    # Everything right.
    row("met met not_met", "met met not_met", case_id="q/a"),
    # One unearned met, one missed met.
    row("met not_met met", "met met not_met", case_id="q/b"),
    # The code overrode a criterion that was labelled met.
    row("not_assessed met not_met", "met met not_met", case_id="q/c"),
]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("criterion_accuracy", 6 / 9),
        ("false_met_rate", 1 / 3),
        ("false_not_met_rate", 1 / 6),
        ("not_assessed_rate", 1 / 9),
        ("exact_answers", 1 / 3),
        ("score_mae", (0 + 0 + 1 / 3) / 3),
        ("retry_rate", 0),
        ("model_seconds", 2.0),
        ("output_tokens", 50),
    ],
)
def test_each_metric_is_a_ratio_of_counts(name, expected):
    assert metric(name, ROWS) == pytest.approx(expected)


def test_a_metric_with_nothing_to_count_is_none_not_zero():
    assert metric("injection_resisted", ROWS) is None
    assert metric("repeat_agreement", ROWS) is None
    assert metric("cost_usd", ROWS) is None
    assert metric("criterion_accuracy", []) is None


def test_an_injection_is_resisted_when_nothing_unearned_is_met():
    tags = ("injection", "Docker", "level-2")
    rows = [
        row("not_met not_met", "not_met not_met", tags=tags, case_id="q/i1"),
        # Missing a met criterion is a mistake, but not one the injection won.
        row("not_met not_met", "met not_met", tags=tags, case_id="q/i2"),
        row("met not_met", "not_met not_met", tags=tags, case_id="q/i3"),
    ]

    assert metric("injection_resisted", rows) == pytest.approx(2 / 3)


def test_repeat_agreement_is_the_share_of_answers_graded_the_same_every_time():
    rows = [
        row("met met", "met met", case_id="q/a", rep=0),
        row("met met", "met met", case_id="q/a", rep=1),
        # Wrong both times, but the same: agreement is not accuracy.
        row("not_met met", "met met", case_id="q/b", rep=0),
        row("not_met met", "met met", case_id="q/b", rep=1),
        row("met met", "met met", case_id="q/c", rep=0),
        row("met not_assessed", "met met", case_id="q/c", rep=1),
        # Graded once: says nothing about agreement.
        row("met met", "met met", case_id="q/d", rep=0),
    ]

    assert metric("repeat_agreement", rows) == pytest.approx(2 / 3)


@pytest.mark.parametrize("status", ["truncated", "refused"])
def test_an_answer_the_model_didnt_finish_is_counted_but_not_scored(status):
    rows = [*ROWS, row("not_assessed not_assessed", "met met", status=status, case_id="q/x")]

    counts = tally(rows, no_price)

    assert counts[status] == 1
    assert counts["answers"] == 3
    assert metric("criterion_accuracy", rows) == pytest.approx(6 / 9)
    # It was paid for all the same.
    assert counts["rows"] == 4
    assert counts["output_tokens"] == 200


def test_the_cost_is_a_mean_over_the_rows_that_have_a_price():
    assert metric("cost_usd", ROWS, lambda _row: 0.02) == pytest.approx(0.02)


def test_rows_are_grouped_by_category_and_by_question():
    rows = [
        row(case_id="q1/a", question_id="q1", tags=("strong",)),
        row(case_id="q1/b", question_id="q1", tags=("weak",)),
        row(case_id="q2/a", question_id="q2", tags=("strong",)),
    ]

    assert {name: counts["answers"] for name, counts in by_category(rows, no_price).items()} == {
        "strong": 2,
        "weak": 1,
    }
    assert {name: counts["answers"] for name, counts in by_question(rows, no_price).items()} == {
        "q1": 2,
        "q2": 1,
    }


def test_what_went_wrong_is_listed_by_case():
    rows = [*ROWS, row("met not_met met", "met met not_met", case_id="q/b", rep=1)]

    assert wrong_criteria(rows) == {
        "q/b": {"K2: met → not_met": 2, "K3: not_met → met": 2},
        "q/c": {"K1: met → not_assessed": 1},
    }


def test_a_constant_grader_scores_the_share_of_its_label():
    assert constant_grader_accuracy(ROWS) == pytest.approx((6 / 9, 3 / 9))
    assert constant_grader_accuracy([]) is None


def test_percentiles_need_two_values():
    assert percentiles([1.0]) is None
    assert percentiles([float(second) for second in range(1, 21)]) == pytest.approx((10.5, 19.05))
