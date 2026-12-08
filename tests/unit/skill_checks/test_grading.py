from decimal import Decimal
from fractions import Fraction

import pytest

from go_beyond_your_stack.skill_checks.grading import (
    CriterionOutcome,
    CriterionResult,
    Judgement,
    Scoring,
    check_judgements,
    check_score,
    explain_back_score,
    multiple_choice_score,
    none_assessed,
    none_met,
    too_short_to_grade,
    verdict,
)
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, Rubric
from tests.question_bank import multiple_choice, rubric

# Three Criteria, K1 to K3, worth 2, 1 and 1 points.
RUBRIC = Rubric.model_validate(rubric())
ANSWER = "An index speeds up reads. It slows down writes, because every write updates it too."
# The service defaults: MC weighs 1.0, EB 1.5, and 70% passes.
SCORING = Scoring(Decimal("1.0"), Decimal("1.5"), Decimal("0.7"))


def met(criterion: str, evidence: str | None = "speeds up reads") -> Judgement:
    return Judgement(id=criterion, met=True, evidence=evidence)


def not_met(criterion: str, reason: str | None = "Your answer leaves out the cost.") -> Judgement:
    return Judgement(id=criterion, met=False, reason=reason)


def result(criterion: str, outcome: CriterionOutcome, **text: str) -> CriterionResult:
    return CriterionResult(id=criterion, result=outcome, **text)


def test_judgements_that_pass_the_checks_stand_v10():
    judgements = [met("K1"), not_met("K2"), met("K3", "it SLOWS down   writes")]

    checked = check_judgements(RUBRIC, ANSWER, judgements)

    assert checked.criteria == (
        result("K1", "met", evidence="speeds up reads"),
        result("K2", "not_met", reason="Your answer leaves out the cost."),
        # The passage as the answer has it, not the grader's quote (V15).
        result("K3", "met", evidence="It slows down writes"),
    )
    assert (checked.overridden, checked.problems) == ((), ())


def test_results_follow_the_rubric_whatever_order_the_grader_used_v10():
    checked = check_judgements(RUBRIC, ANSWER, [not_met("K3"), met("K1"), not_met("K2")])

    assert [(c.id, c.result) for c in checked.criteria] == [
        ("K1", "met"),
        ("K2", "not_met"),
        ("K3", "not_met"),
    ]


def test_a_quote_that_isnt_in_the_answer_never_makes_a_criterion_met_av4():
    judgements = [met("K1", "an index always makes everything faster"), not_met("K2"), met("K3")]

    checked = check_judgements(RUBRIC, ANSWER, judgements)

    assert checked.criteria[0] == result("K1", "not_assessed")
    assert [c.result for c in checked.criteria[1:]] == ["not_met", "met"]
    assert checked.overridden == ("K1",)
    assert len(checked.problems) == 1
    assert (
        "K1: the evidence 'an index always makes everything faster' is not in the answer"
        in (checked.problems[0])
    )


@pytest.mark.parametrize(
    ("judgement", "problem"),
    [
        pytest.param(met("K2", None), "K2: it is met, so it needs evidence", id="met, none"),
        pytest.param(met("K2", "  "), "K2: it is met, so it needs evidence", id="met, blank"),
        pytest.param(
            not_met("K2", None), "K2: it is not met, so it needs a reason", id="no reason"
        ),
        pytest.param(not_met("K2", "\n"), "K2: it is not met, so it needs a reason", id="blank"),
    ],
)
def test_a_judgement_without_its_evidence_or_reason_is_not_assessed_v10_v11(judgement, problem):
    checked = check_judgements(RUBRIC, ANSWER, [met("K1"), judgement, met("K3")])

    # Neither evidence nor an invented reason (V11).
    assert checked.criteria[1] == result("K2", "not_assessed")
    assert [c.result for c in checked.criteria] == ["met", "not_assessed", "met"]
    assert checked.overridden == ("K2",)
    assert [p.startswith(problem) for p in checked.problems] == [True]


def test_a_reason_given_with_a_met_criterion_is_dropped_and_evidence_with_an_unmet_one_too():
    judgements = [
        Judgement(id="K1", met=True, evidence="speeds up reads", reason="Well explained."),
        Judgement(
            id="K2", met=False, evidence="speeds up reads", reason=" Your answer stops there. "
        ),
        met("K3"),
    ]

    checked = check_judgements(RUBRIC, ANSWER, judgements)

    assert checked.criteria[:2] == (
        result("K1", "met", evidence="speeds up reads"),
        result("K2", "not_met", reason="Your answer stops there."),
    )


@pytest.mark.parametrize(
    ("judgements", "faults"),
    [
        pytest.param([met("K1"), met("K2")], "missing K3", id="missing"),
        pytest.param([met("K1"), met("K2"), met("K3"), met("K4")], "unknown K4", id="extra"),
        pytest.param(
            [met("K1"), met("K2"), met("K2"), met("K3")], "K2 given 2 times", id="duplicated"
        ),
        pytest.param(
            [met("K1"), met("k2"), met("K2 ")],
            "missing K2; missing K3; unknown k2; unknown K2 ",
            id="other spellings",
        ),
        pytest.param([], "missing K1; missing K2; missing K3", id="none"),
    ],
)
def test_judgements_that_dont_name_the_rubrics_criteria_assess_nothing_v10_v11(judgements, faults):
    checked = check_judgements(RUBRIC, ANSWER, judgements)

    assert checked.criteria == tuple(result(k, "not_assessed") for k in ("K1", "K2", "K3"))
    assert checked.overridden == ("K1", "K2", "K3")
    assert checked.problems == (
        f"Judge each criterion of the rubric exactly once (K1, K2, K3): {faults}.",
    )


@pytest.mark.parametrize(
    ("answer", "too_short"),
    [
        (None, True),
        ("", True),
        ("  \n ", True),
        ("Indexes", True),
        ("  Indexes.  ", True),
        ("Indexes help", False),
        ("An index speeds up reads.", False),
    ],
)
def test_an_empty_or_one_word_answer_is_too_short_to_grade_v12(answer, too_short):
    assert too_short_to_grade(answer) is too_short


def test_an_answer_too_short_to_grade_meets_no_criterion_and_gets_no_reason_v12():
    grading = none_met(RUBRIC)

    assert grading.criteria == tuple(result(k, "not_met") for k in ("K1", "K2", "K3"))
    assert (grading.overridden, grading.retries) == ((), 0)
    assert explain_back_score(RUBRIC, grading.criteria) == 0


def test_unusable_grader_output_assesses_no_criterion_v11():
    grading = none_assessed(RUBRIC, retries=1, problem="The output had no criteria.")

    assert grading.criteria == tuple(result(k, "not_assessed") for k in ("K1", "K2", "K3"))
    assert (grading.overridden, grading.retries) == (("K1", "K2", "K3"), 1)
    assert grading.problems == ("The output had no criteria.",)
    assert explain_back_score(RUBRIC, grading.criteria) == 0


@pytest.mark.parametrize(
    ("chosen", "score"), [(2, 1), (0, 0), (1, 0), (3, 0), pytest.param(None, 0, id="unanswered")]
)
def test_a_multiple_choice_question_scores_1_only_for_the_correct_option_v9(chosen, score):
    question = MultipleChoice.model_validate(multiple_choice(correct=2))

    assert multiple_choice_score(question, chosen) == score


@pytest.mark.parametrize(
    ("outcomes", "score"),
    [
        (("met", "met", "met"), Fraction(1)),
        (("met", "not_met", "not_met"), Fraction(1, 2)),
        (("not_met", "met", "met"), Fraction(1, 2)),
        (("not_met", "met", "not_assessed"), Fraction(1, 4)),
        (("not_assessed", "not_assessed", "not_met"), Fraction(0)),
    ],
)
def test_an_explain_back_score_is_the_met_points_over_the_rubrics_points_v10(outcomes, score):
    criteria = [result(f"K{n}", outcome) for n, outcome in enumerate(outcomes, start=1)]

    assert explain_back_score(RUBRIC, criteria) == score


def test_thirds_of_a_rubric_add_up_exactly_v10():
    thirds = Rubric.model_validate(rubric(points=(1, 1, 1)))
    criteria = [result("K1", "met"), result("K2", "met"), result("K3", "not_met")]

    assert explain_back_score(thirds, criteria) == Fraction(2, 3)


def scores(mc: list[Fraction | int], eb: list[Fraction | int]) -> list:
    return [("mc", Fraction(s)) for s in mc] + [("eb", Fraction(s)) for s in eb]


# The default check, 2 MC + 3 EB: sum(kind weight) = 2 * 1.0 + 3 * 1.5 = 6.5.
@pytest.mark.parametrize(
    ("mc", "eb", "score", "passed"),
    [
        pytest.param([1, 1], [1, 1, 1], Fraction(1), "pass", id="everything right"),
        pytest.param([0, 0], [0, 0, 0], Fraction(0), "fail", id="everything wrong"),
        pytest.param([1, 1], [0, 0, 0], Fraction(4, 13), "fail", id="only the MC ones"),
        pytest.param([0, 0], [1, 1, 1], Fraction(9, 13), "fail", id="only the EB ones: 69.2%"),
        pytest.param([1, 0], [1, 1, Fraction(1, 2)], Fraction(19, 26), "pass", id="73.1%"),
        pytest.param(
            [1, 1], [1, Fraction(1, 2), Fraction(1, 4)], Fraction(37, 52), "pass", id="71.2%"
        ),
        pytest.param(
            [1, 1],
            [1, Fraction(1, 2), Fraction(1, 5)],
            Fraction(7, 10),
            "pass",
            id="exactly at the pass mark",
        ),
        pytest.param(
            [1, 1],
            [1, Fraction(1, 2), Fraction(1, 6)],
            Fraction(9, 13),
            "fail",
            id="just below the pass mark: 69.2%",
        ),
    ],
)
def test_score_and_verdict_of_a_skill_check_v13_v14_av7(mc, eb, score, passed):
    assert check_score(scores(mc, eb), SCORING) == score
    assert verdict(score, SCORING.pass_mark) == passed


def test_a_score_at_the_pass_mark_passes_with_weights_that_floats_would_round_v13_v14():
    # In floats 0.1 + 0.2 + 0.2 + 0.2 is 0.7000000000000001; exactly, it is the pass mark.
    scoring = Scoring(Decimal("0.1"), Decimal("0.2"), Decimal("0.7"))

    score = check_score(scores([1, 0, 0, 0], [1, 1, 1]), scoring)

    assert score == Fraction(7, 10)
    assert verdict(score, scoring.pass_mark) == "pass"
    assert verdict(score - Fraction(1, 10**12), scoring.pass_mark) == "fail"


def test_the_kind_weights_decide_what_a_question_counts_for_v13():
    equal = Scoring(Decimal(1), Decimal(1), Decimal("0.7"))
    answers = scores([1, 1], [0, 0, 0])

    assert check_score(answers, equal) == Fraction(2, 5)
    assert check_score(answers, SCORING) == Fraction(4, 13)


def test_a_check_of_one_kind_only_is_scored_over_that_kind_v13():
    assert check_score(scores([1, 0, 1], []), SCORING) == Fraction(2, 3)
    assert check_score(scores([], [1, Fraction(1, 2)]), SCORING) == Fraction(3, 4)


@pytest.mark.parametrize(
    ("score", "pass_mark", "passed"),
    [
        (Fraction(7, 10), "0.7", "pass"),
        (Fraction(69, 100), "0.7", "fail"),
        (Fraction(1), "1", "pass"),
        (Fraction(0), "0", "pass"),
        (Fraction(1, 2), "0.50", "pass"),
    ],
)
def test_a_score_at_or_above_the_pass_mark_passes_v14(score, pass_mark, passed):
    assert verdict(score, Decimal(pass_mark)) == passed
