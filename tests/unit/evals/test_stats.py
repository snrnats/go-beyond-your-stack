from evals.metrics import METRICS, by_question, tally
from evals.stats import difference, estimate
from tests.unit.evals.factories import row

BY_NAME = {metric.name: metric for metric in METRICS}
ACCURACY = BY_NAME["criterion_accuracy"]
FALSE_MET = BY_NAME["false_met_rate"]


def no_price(_row):
    return None


def clusters(results_by_question: dict[str, list[str]]):
    """Rows labelled `met not_met` for each question, with the results given."""
    rows = [
        row(results, "met not_met", question_id=question, case_id=f"{question}/{number}")
        for question, answers in results_by_question.items()
        for number, results in enumerate(answers)
    ]
    return by_question(rows, no_price)


RIGHT, UNEARNED = "met not_met", "met met"
MIXED = clusters({f"q{n}": [RIGHT, UNEARNED] if n % 2 else [RIGHT, RIGHT] for n in range(8)})
PERFECT = clusters({f"q{n}": [RIGHT, RIGHT] for n in range(8)})
BROKEN = clusters({f"q{n}": [UNEARNED, UNEARNED] for n in range(8)})


def test_an_estimate_has_its_value_inside_an_interval_from_redrawn_questions():
    found = estimate(ACCURACY, MIXED)

    assert found is not None
    assert found.value == 0.875
    assert found.low < found.value < found.high
    assert estimate(ACCURACY, MIXED) == found


def test_questions_that_all_agree_leave_no_interval():
    found = estimate(ACCURACY, PERFECT)

    assert found is not None
    assert (found.low, found.value, found.high) == (1.0, 1.0, 1.0)


def test_nothing_to_measure_is_no_estimate():
    assert estimate(BY_NAME["repeat_agreement"], MIXED) is None
    assert estimate(ACCURACY, {}) is None
    assert difference(BY_NAME["cost_usd"], MIXED, MIXED) is None


def test_a_run_against_itself_is_within_noise():
    found = difference(ACCURACY, MIXED, MIXED)

    assert found is not None
    assert found.change == 0
    assert found.verdict == "within noise"


def test_a_change_on_every_question_is_better_or_worse_by_what_the_metric_wants():
    more_accurate = difference(ACCURACY, BROKEN, PERFECT)
    fewer_unearned = difference(FALSE_MET, BROKEN, PERFECT)
    more_unearned = difference(FALSE_MET, PERFECT, BROKEN)

    assert more_accurate is not None
    assert more_accurate.verdict == "better"
    assert more_accurate.change == 0.5
    assert fewer_unearned is not None
    assert fewer_unearned.verdict == "better"
    assert more_unearned is not None
    assert more_unearned.verdict == "worse"
    assert more_unearned.low > 0


def test_a_change_on_a_few_questions_could_be_chance():
    one_slip = clusters({f"q{n}": [RIGHT, UNEARNED if n == 0 else RIGHT] for n in range(8)})

    found = difference(ACCURACY, PERFECT, one_slip)

    assert found is not None
    assert found.change < 0
    assert found.verdict == "within noise"


def test_runs_are_compared_on_the_questions_they_share():
    fewer = {question: counts for question, counts in BROKEN.items() if question in {"q0", "q1"}}

    found = difference(ACCURACY, MIXED, fewer)

    assert found is not None
    assert found.a == 0.875
    assert found.b == 0.5
    assert tally([], no_price) == {}
