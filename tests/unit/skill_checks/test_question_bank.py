import random
from collections import Counter

import pytest
from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.skill_checks.answers import MAX_ANSWER_LENGTH
from go_beyond_your_stack.skill_checks.grading import (
    CriterionOutcome,
    CriterionResult,
    ExplainBackGrading,
)
from go_beyond_your_stack.skill_checks.question_bank import (
    Counts,
    ExplainBackDraft,
    FillReport,
    MultipleChoiceDraft,
    answers_correctly,
    fill_report,
    meets_every_criterion,
    misses_a_criterion,
    multiple_choice_of,
    nothing_assessed,
    repeats,
    rubric_of,
)
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, Rubric
from tests.question_bank import RIGHT, explain_back_draft, multiple_choice, multiple_choice_draft


def seeded(seed: int = 0) -> random.Random:
    return random.Random(seed)  # noqa: S311 - a shuffle, not a secret


def mc_draft(**changes) -> MultipleChoiceDraft:
    return MultipleChoiceDraft.model_validate({**multiple_choice_draft(), **changes})


def eb_draft(*points: int, **changes) -> ExplainBackDraft:
    draft = explain_back_draft(points=points or (2, 1, 1))
    return ExplainBackDraft.model_validate({**draft, **changes})


def option(text: str = "Wrong", *, correct: bool = False, misconception: str | None = "A belief"):
    return {"text": text, "correct": correct, "misconception": misconception}


def right(text: str = RIGHT) -> dict:
    return option(text, correct=True, misconception=None)


def grading(*outcomes: CriterionOutcome) -> ExplainBackGrading:
    return ExplainBackGrading(
        tuple(
            CriterionResult(id=f"K{number}", result=outcome)
            for number, outcome in enumerate(outcomes, start=1)
        )
    )


@given(seed=st.integers(), correct=st.integers(min_value=0, max_value=3))
def test_a_shuffled_draft_keeps_one_correct_option_and_each_misconception_on_its_option_v1(
    seed, correct
):
    draft = multiple_choice_draft(correct=correct)

    question = multiple_choice_of(MultipleChoiceDraft.model_validate(draft), seeded(seed))

    assert isinstance(question, MultipleChoice)
    # The same options, whole, in some order: the content types say the rest (`questions.py`).
    shuffled = [drafted.model_dump() for drafted in question.options]
    assert sorted(shuffled, key=str) == sorted(draft["options"], key=str)
    assert [drafted.text for drafted in question.options if drafted.correct] == [RIGHT]


def test_the_shuffle_moves_the_correct_option_and_follows_the_random_source_v1():
    def position(seed: int) -> int:
        question = multiple_choice_of(mc_draft(), seeded(seed))
        assert isinstance(question, MultipleChoice)
        return [drafted.text for drafted in question.options].index(RIGHT)

    positions = Counter(position(seed) for seed in range(40))

    # Drafted first, the correct option ends up anywhere; the same source puts it the same place.
    assert set(positions) == {0, 1, 2, 3}
    assert [position(7) for _ in range(3)] == [position(7)] * 3


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        pytest.param({"prompt": " \n"}, "The prompt is empty", id="no prompt"),
        pytest.param({"options": [right(), option(), option()]}, "at least 4", id="3 options"),
        pytest.param({"options": [right(), *[option()] * 4]}, "at most 4 items", id="5 options"),
        pytest.param({"options": [option()] * 4}, "Exactly one option", id="no correct option"),
        pytest.param(
            {"options": [right(), right("Too"), option(), option()]},
            "Exactly one option",
            id="two correct options",
        ),
        pytest.param(
            {"options": [right(), option(), option(), option(misconception=None)]},
            "A wrong option needs its misconception",
            id="a wrong option without a misconception",
        ),
        pytest.param(
            {"options": [option(correct=True), option(), option(), option()]},
            "The correct option has no misconception",
            id="a misconception on the correct option",
        ),
        pytest.param(
            {"options": [right(), option(), option(), option(text="")]},
            "at least 1 character",
            id="an option without text",
        ),
        pytest.param(
            {"options": [right(), option("A"), option("B"), option(text=" \n")]},
            "at least 1 character",
            id="an option of whitespace",
        ),
        pytest.param(
            {"options": [right(), option("A"), option("B"), option("C", misconception=" ")]},
            "at least 1 character",
            id="a misconception of whitespace",
        ),
        pytest.param(
            {"options": [right(), option("A"), option("B"), option(" a ")]},
            "The options must have different texts",
            id="the same option twice",
        ),
    ],
)
def test_a_draft_that_isnt_a_multiple_choice_question_is_rejected_v1(changes, problem):
    rejected = multiple_choice_of(mc_draft(**changes), seeded())

    assert isinstance(rejected, str)
    assert problem in rejected


def test_a_draft_is_read_and_stored_without_the_whitespace_around_its_texts_v1():
    spaced = multiple_choice_draft("  What is a type?\n")
    spaced["options"][0]["text"] = f" {RIGHT}\n"
    draft = mc_draft(**spaced)

    question = multiple_choice_of(draft, seeded())

    assert draft.prompt == "What is a type?"
    assert eb_draft(prompt="\tWhy?  ").prompt == "Why?"
    assert isinstance(question, MultipleChoice)
    assert RIGHT in [drafted.text for drafted in question.options]


@pytest.mark.parametrize(
    ("prompts", "known", "repeated"),
    [
        pytest.param(["A?", "B?"], [], [False, False], id="new prompts"),
        pytest.param(["A?", "B?"], ["B?", "C?"], [False, True], id="a banked prompt"),
        pytest.param(["A?", "B?", "A?"], [], [False, False, True], id="an earlier draft's"),
        pytest.param(["A?", "A?", "A?"], [], [False, True, True], id="twice over"),
        pytest.param(
            ["what  IS\ta type?"], ["What is a type?"], [True], id="but for case and whitespace"
        ),
        pytest.param(["Straße?"], ["STRASSE?"], [True], id="case folded, not lowered"),
        pytest.param(["What is a type"], ["What is a type?"], [False], id="other punctuation"),
        pytest.param([], ["A?"], [], id="no drafts"),
    ],
)
def test_a_draft_repeats_a_banked_prompt_or_an_earlier_drafts_v2(prompts, known, repeated):
    assert repeats(prompts, known) == repeated


def test_the_longest_reference_answer_is_the_longest_answer_a_user_may_give_v3():
    longest = "a " * (MAX_ANSWER_LENGTH // 2)

    assert isinstance(rubric_of(eb_draft(strong_answer=longest, weak_answer=longest)), Rubric)


@pytest.mark.parametrize("points", [(2, 1, 1), (1, 1, 1, 1), (3, 2, 1, 1, 1)])
def test_the_code_numbers_the_criteria_of_a_drafted_rubric_v1(points):
    rubric = rubric_of(eb_draft(*points))

    assert isinstance(rubric, Rubric)
    assert [(criterion.id, criterion.text, criterion.points) for criterion in rubric.criteria] == [
        (f"K{number}", f"Criterion {number}", worth) for number, worth in enumerate(points, 1)
    ]


@pytest.mark.parametrize(
    ("draft", "problem"),
    [
        pytest.param(eb_draft(prompt=""), "The prompt is empty", id="no prompt"),
        pytest.param(eb_draft(prompt=" \n"), "The prompt is empty", id="a prompt of whitespace"),
        pytest.param(
            eb_draft(criteria=[{"text": " \t", "points": 1}] * 3),
            "at least 1 character",
            id="a criterion of whitespace",
        ),
        pytest.param(
            eb_draft(strong_answer="a " * (MAX_ANSWER_LENGTH // 2) + "b"),
            "The strong reference answer is longer than 10000 characters",
            id="a strong answer no user could submit",
        ),
        pytest.param(
            eb_draft(weak_answer="word " * MAX_ANSWER_LENGTH),
            "The weak reference answer is longer than 10000 characters",
            id="a weak answer no user could submit",
        ),
        pytest.param(eb_draft(1, 1), "at least 3 items", id="2 criteria"),
        pytest.param(eb_draft(1, 1, 1, 1, 1, 1), "at most 5 items", id="6 criteria"),
        pytest.param(eb_draft(2, 1, 0), "criteria.2.points", id="a criterion worth nothing"),
        pytest.param(
            eb_draft(criteria=[{"text": "", "points": 1}] * 3),
            "at least 1 character",
            id="a criterion without text",
        ),
        pytest.param(
            eb_draft(strong_answer="Indexes."),
            "The strong reference answer is too short to grade",
            id="a one-word strong answer",
        ),
        pytest.param(
            eb_draft(weak_answer=" "),
            "The weak reference answer is too short to grade",
            id="no weak answer",
        ),
    ],
)
def test_a_draft_that_isnt_an_explain_back_question_is_rejected_v1_v3(draft, problem):
    rejected = rubric_of(draft)

    assert isinstance(rejected, str)
    assert problem in rejected


@pytest.mark.parametrize(
    ("chosen", "kept"),
    [(2, True), (0, False), (3, False), (4, False), (-2, False)],
)
def test_an_mc_question_is_kept_only_if_the_independent_answer_is_the_key_v3(chosen, kept):
    question = MultipleChoice.model_validate(multiple_choice(correct=2))

    assert answers_correctly(question, chosen) is kept


@pytest.mark.parametrize(
    ("outcomes", "kept"),
    [
        (("met", "met", "met"), True),
        (("met", "not_met", "met"), False),
        (("met", "met", "not_assessed"), False),
        (("not_met", "not_met", "not_met"), False),
        # No Criterion at all meets them all. A fill never gets here with one: a Rubric has
        # 3 to 5 Criteria, the grader answers for each, and a grading that assessed nothing,
        # as an empty one did, is an error before this is asked (`nothing_assessed`).
        ((), True),
    ],
)
def test_the_strong_reference_answer_must_meet_every_criterion_v3(outcomes, kept):
    assert meets_every_criterion(grading(*outcomes)) is kept


@pytest.mark.parametrize(
    ("outcomes", "kept"),
    [
        (("met", "not_met", "met"), True),
        (("not_met", "not_met", "not_met"), True),
        (("not_assessed", "not_met", "met"), True),
        (("met", "met", "met"), False),
        (("met", "not_assessed", "met"), False),
    ],
)
def test_the_weak_reference_answer_must_miss_a_criterion_v3(outcomes, kept):
    assert misses_a_criterion(grading(*outcomes)) is kept


@pytest.mark.parametrize(
    ("outcomes", "nothing"),
    [
        (("not_assessed", "not_assessed", "not_assessed"), True),
        (("not_assessed", "not_met", "not_assessed"), False),
        (("met", "met", "not_assessed"), False),
        (("not_met", "not_met", "not_met"), False),
        ((), True),
    ],
)
def test_a_grading_that_assessed_nothing_says_nothing_about_the_question_v11(outcomes, nothing):
    assert nothing_assessed(grading(*outcomes)) is nothing


def test_the_report_counts_what_became_of_every_requested_question_v4():
    report = fill_report(
        Counts(mc=4, eb=6),
        {
            "mc": ["stored", "rejected", "stored", "stored"],
            "eb": ["stored", "error", "stored", "stored", "stored", "stored"],
        },
    )

    assert report.model_dump() == {
        "requested": {"mc": 4, "eb": 6},
        "stored": {"mc": 3, "eb": 5},
        "rejected": {"mc": 1, "eb": 0},
        "errors": {"mc": 0, "eb": 1},
    }


def test_a_requested_question_that_was_never_drafted_is_an_error_v4():
    # The MC generator's call failed; the EB one wrote 2 of the 3 questions asked for.
    report = fill_report(Counts(mc=2, eb=3), {"eb": ["stored", "rejected"]})

    assert report == FillReport(
        requested=Counts(mc=2, eb=3),
        stored=Counts(eb=1),
        rejected=Counts(eb=1),
        errors=Counts(mc=2, eb=1),
    )


_outcomes = st.lists(st.sampled_from(["stored", "rejected", "error"]), max_size=20)


@given(mc=_outcomes, eb=_outcomes, undrafted=st.integers(min_value=0, max_value=20))
def test_requested_is_always_stored_plus_rejected_plus_errors_v4(mc, eb, undrafted):
    requested = Counts(mc=len(mc) + undrafted, eb=len(eb))

    report = fill_report(requested, {"mc": mc, "eb": eb})

    for kind in ("mc", "eb"):
        assert requested.of(kind) == (
            report.stored.of(kind) + report.rejected.of(kind) + report.errors.of(kind)
        )
    assert report.errors.mc == mc.count("error") + undrafted
    assert report.errors.eb == eb.count("error")


def test_more_outcomes_than_requested_questions_is_a_bug_not_a_report():
    with pytest.raises(ValueError, match="2 eb outcomes for 1 requested"):
        fill_report(Counts(eb=1), {"eb": ["stored", "stored"]})
