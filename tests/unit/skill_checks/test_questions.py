from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from go_beyond_your_stack.skill_checks.questions import (
    CheckLength,
    MultipleChoice,
    NoQuestionsError,
    QuestionKind,
    Rubric,
    SelectedQuestion,
    select_questions,
)
from tests.question_bank import multiple_choice, rubric

T1 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
T2, T3 = T1 + timedelta(days=1), T1 + timedelta(days=2)

type Bank = dict[QuestionKind, list[UUID]]


def q(number: int) -> UUID:
    return UUID(int=number)


def new(number: int) -> SelectedQuestion:
    return SelectedQuestion(q(number), repeat=False)


def repeat(number: int) -> SelectedQuestion:
    return SelectedQuestion(q(number), repeat=True)


# V6 for one kind, with a check length of 2: `banked` question numbers, `served` as
# number → when the user was last served it, and the questions `expected` in order.
@pytest.mark.parametrize(
    ("banked", "served", "expected"),
    [
        pytest.param([3, 1, 2], {}, [new(1), new(2)], id="nothing served: by question id"),
        pytest.param([1, 2, 3, 4], {1: T1, 2: T1}, [new(3), new(4)], id="unseen ones first"),
        pytest.param(range(1, 7), {2: T1, 5: T2}, [new(1), new(3)], id="AV3: 2 of 6 seen"),
        pytest.param(
            [1, 2, 3], {1: T2, 2: T1}, [new(3), repeat(2)], id="the last unseen one, then a repeat"
        ),
        pytest.param(
            [1, 2, 3], {1: T3, 2: T1, 3: T2}, [repeat(2), repeat(3)], id="least recently served"
        ),
        pytest.param([1, 2, 3], {3: T1, 1: T1, 2: T2}, [repeat(1), repeat(3)], id="ties by id"),
        pytest.param([1, 2], {2: T1, 1: T2}, [repeat(2), repeat(1)], id="the whole bank again"),
        pytest.param([1, 2], {9: T1}, [new(1), new(2)], id="questions no longer banked"),
    ],
)
def test_select_questions_v6(banked, served, expected):
    selected = select_questions(
        {"mc": [q(n) for n in banked]},
        {q(n): at for n, at in served.items()},
        CheckLength(mc=2, eb=0),
    )

    assert selected == expected


def test_the_mc_questions_come_first_then_the_eb_ones():
    bank: Bank = {"eb": [q(1), q(2), q(3), q(4)], "mc": [q(7), q(6), q(5)]}

    selected = select_questions(bank, {q(1): T1, q(5): T1}, CheckLength(mc=2, eb=3))

    assert selected == [new(6), new(7), new(2), new(3), new(4)]


@pytest.mark.parametrize(
    ("bank", "detail"),
    [
        pytest.param({"mc": [q(1)], "eb": [q(2), q(3), q(4)]}, "holds 1 MC", id="short of MC"),
        pytest.param({"mc": [q(1), q(2)], "eb": [q(3), q(4)]}, "holds 2 EB", id="short of EB"),
        pytest.param({"eb": [q(2), q(3), q(4)]}, "holds 0 MC", id="no MC at all"),
        pytest.param({}, "holds 0 MC", id="an empty bank"),
    ],
)
def test_a_bank_short_of_a_kind_refuses_the_check_v6(bank, detail):
    with pytest.raises(NoQuestionsError, match=detail) as refused:
        select_questions(bank, {}, CheckLength(mc=2, eb=3))

    assert refused.value.code == "no-questions"


def test_a_kind_the_check_needs_none_of_can_be_missing_from_the_bank():
    assert select_questions({"mc": [q(1)]}, {}, CheckLength(mc=1, eb=0)) == [new(1)]


numbers = st.integers(min_value=0, max_value=11)
times = st.sampled_from([T1, T2, T3])


@given(
    mc=st.lists(numbers, unique=True),
    eb=st.lists(numbers.map(lambda n: n + 100), unique=True),
    served=st.dictionaries(st.one_of(numbers, numbers.map(lambda n: n + 100)), times),
    length=st.builds(CheckLength, mc=st.integers(0, 6), eb=st.integers(0, 6)),
)
def test_a_selection_is_the_check_length_without_duplicates_or_early_repeats_v6(
    mc, eb, served, length
):
    bank: Bank = {"mc": [q(n) for n in mc], "eb": [q(n) for n in eb]}
    last_served = {q(n): at for n, at in served.items()}

    if len(mc) < length.mc or len(eb) < length.eb:
        with pytest.raises(NoQuestionsError):
            select_questions(bank, last_served, length)
        return
    selected = select_questions(bank, last_served, length)

    ids = [question.id for question in selected]
    assert len(set(ids)) == len(ids) == length.mc + length.eb
    for kind, picked in (("mc", selected[: length.mc]), ("eb", selected[length.mc :])):
        picked_ids = {question.id for question in picked}
        assert picked_ids <= set(bank[kind])
        assert all(question.repeat == (question.id in last_served) for question in picked)
        left = set(bank[kind]) - picked_ids
        if any(question.repeat for question in picked):
            # A repeat is served only when no unseen question of its kind is left, and no
            # question left in the bank was served less recently.
            assert all(question in last_served for question in left)
            latest = max(last_served[question.id] for question in picked if question.repeat)
            assert all(last_served[question] >= latest for question in left)
    reordered: Bank = {kind: banked[::-1] for kind, banked in bank.items()}
    assert select_questions(reordered, last_served, length) == selected


def test_a_multiple_choice_has_four_options_with_one_correct_v1():
    content = MultipleChoice.model_validate(multiple_choice(correct=2))

    assert [option.correct for option in content.options] == [False, False, True, False]
    assert [option.misconception for option in content.options] == [
        "Misconception 0",
        "Misconception 1",
        None,
        "Misconception 3",
    ]


def test_the_texts_of_a_question_are_kept_without_the_whitespace_around_them_v1():
    options = multiple_choice()["options"]
    options[1] |= {"text": "  Option 1\n", "misconception": "\tA belief "}
    criteria = rubric()["criteria"]
    criteria[0]["text"] = " One idea\n"

    stored_option = MultipleChoice.model_validate({"options": options}).options[1]
    stored_criterion = Rubric.model_validate({"criteria": criteria}).criteria[0]

    assert (stored_option.text, stored_option.misconception) == ("Option 1", "A belief")
    assert stored_criterion.text == "One idea"


def option(text="Option", *, correct=False, **fields) -> dict:
    misconception = None if correct else "Misconception"
    return {"text": text, "correct": correct, "misconception": misconception, **fields}


RIGHT, WRONG = option(correct=True), option()


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        pytest.param([RIGHT, WRONG, WRONG], "at least 4", id="3 options"),
        pytest.param([RIGHT, WRONG, WRONG, WRONG, WRONG], "at most 4", id="5 options"),
        pytest.param([WRONG] * 4, "Exactly one option", id="none correct"),
        pytest.param([RIGHT, RIGHT, WRONG, WRONG], "Exactly one option", id="two correct"),
        pytest.param(
            [RIGHT, WRONG, WRONG, option(misconception=None)],
            "needs its misconception",
            id="a wrong option without a misconception",
        ),
        pytest.param(
            [option(correct=True, misconception="None"), WRONG, WRONG, WRONG],
            "has no misconception",
            id="a correct option with a misconception",
        ),
        pytest.param([RIGHT, WRONG, WRONG, option(text="")], "at least 1 character", id="no text"),
        pytest.param(
            [RIGHT, WRONG, WRONG, option(text=" \n\t")], "at least 1 character", id="a blank text"
        ),
        pytest.param(
            [RIGHT, WRONG, WRONG, option(misconception="")],
            "at least 1 character",
            id="an empty misconception",
        ),
        pytest.param(
            [RIGHT, WRONG, WRONG, option(misconception="  ")],
            "at least 1 character",
            id="a blank misconception",
        ),
        pytest.param(
            [option("A", correct=True), option("B"), option("C"), option("b")],
            "different texts",
            id="the same text twice, but for its case",
        ),
        pytest.param(
            [option("A", correct=True), option("B"), option("C"), option(" A\n")],
            "different texts",
            id="the correct text twice, but for the space around it",
        ),
        pytest.param(
            [RIGHT, WRONG, WRONG, option(hint="x")], "Extra inputs", id="an unknown field"
        ),
    ],
)
def test_an_invalid_multiple_choice_is_rejected_v1(options, problem):
    with pytest.raises(ValidationError, match=problem):
        MultipleChoice.model_validate({"options": options})


@pytest.mark.parametrize("points", [(1, 1, 1), (3, 2, 1, 1), (5, 4, 3, 2, 1)])
def test_a_rubric_has_three_to_five_criteria_numbered_from_k1_v1(points):
    content = Rubric.model_validate(rubric(points))

    assert [(c.id, c.points) for c in content.criteria] == [
        (f"K{number}", worth) for number, worth in enumerate(points, start=1)
    ]


def criteria(*ids: str, **fields) -> list[dict]:
    return [
        {"id": criterion_id, "text": "Criterion", "points": 1, **fields} for criterion_id in ids
    ]


@pytest.mark.parametrize(
    ("items", "problem"),
    [
        pytest.param(criteria("K1", "K2"), "at least 3", id="2 criteria"),
        pytest.param(criteria("K1", "K2", "K3", "K4", "K5", "K6"), "at most 5", id="6 criteria"),
        pytest.param(criteria("K1", "K2", "K2"), "must be K1, K2, K3", id="a duplicate id"),
        pytest.param(criteria("K1", "K2", "K4"), "must be K1, K2, K3", id="a gap in the ids"),
        pytest.param(criteria("K2", "K1", "K3"), "must be K1, K2, K3", id="ids out of order"),
        pytest.param(criteria("k1", "k2", "k3"), "must be K1, K2, K3", id="other ids"),
        pytest.param(criteria("K1", "K2", "K3", points=0), "greater than or equal to 1", id="0"),
        pytest.param(criteria("K1", "K2", "K3", points=1.5), "valid integer", id="half a point"),
        pytest.param(criteria("K1", "K2", "K3", points="2"), "valid integer", id="text points"),
        pytest.param(criteria("K1", "K2", "K3", text=""), "at least 1 character", id="no text"),
        pytest.param(criteria("K1", "K2", "K3", text=" "), "at least 1 character", id="blank text"),
    ],
)
def test_an_invalid_rubric_is_rejected_v1(items, problem):
    with pytest.raises(ValidationError, match=problem):
        Rubric.model_validate({"criteria": items})
