from uuid import UUID

import pytest

from go_beyond_your_stack.skill_checks.answers import Answer, answer_problems
from go_beyond_your_stack.skill_checks.questions import QuestionKind

MC, EB, OTHER = UUID(int=1), UUID(int=2), UUID(int=9)
KINDS: dict[UUID, QuestionKind] = {MC: "mc", EB: "eb"}


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param([Answer(MC, option=3), Answer(EB, text="Because it is hashed.")], id="all"),
        pytest.param([Answer(EB, text="")], id="an empty text, and a question left out"),
        pytest.param([Answer(MC, option=0)], id="option 0"),
        pytest.param([], id="no answers at all"),
    ],
)
def test_answers_to_the_checks_own_questions_are_valid(answers):
    assert answer_problems(answers, KINDS) == []


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        pytest.param(
            Answer(OTHER, option=1),
            {
                "detail": f"Question {OTHER} is not in this skill check",
                "pointer": "/answers/1/question",
            },
            id="a question of another check",
        ),
        pytest.param(
            Answer(MC, text="The first one"),
            {
                "detail": "A multiple-choice question takes an option, not a text",
                "pointer": "/answers/1/text",
            },
            id="a text for an MC question",
        ),
        pytest.param(
            Answer(MC, option=1, text="The first one"),
            {
                "detail": "A multiple-choice question takes an option, not a text",
                "pointer": "/answers/1/text",
            },
            id="an option and a text for an MC question",
        ),
        pytest.param(
            Answer(MC),
            {"detail": "A multiple-choice question needs an option", "pointer": "/answers/1"},
            id="nothing for an MC question",
        ),
        pytest.param(
            Answer(EB, text="It hashes\x00 the key."),
            {
                "detail": "A text can't contain the NUL character (U+0000)",
                "pointer": "/answers/1/text",
            },
            id="a text with a NUL character",
        ),
        pytest.param(
            Answer(MC, option=4),
            {"detail": "An option is a number from 0 to 3", "pointer": "/answers/1/option"},
            id="an option the question doesn't have",
        ),
        pytest.param(
            Answer(MC, option=-1),
            {"detail": "An option is a number from 0 to 3", "pointer": "/answers/1/option"},
            id="a negative option",
        ),
        pytest.param(
            Answer(EB, option=0),
            {
                "detail": "An explain-back question takes a text, not an option",
                "pointer": "/answers/1/option",
            },
            id="an option for an EB question",
        ),
        pytest.param(
            Answer(EB),
            {"detail": "An explain-back question needs a text", "pointer": "/answers/1"},
            id="nothing for an EB question",
        ),
    ],
)
def test_an_answer_the_check_cant_take_is_a_problem_at_its_pointer(answer, problem):
    kinds: dict[UUID, QuestionKind] = {**KINDS, UUID(int=3): "mc"}

    assert answer_problems([Answer(UUID(int=3), option=2), answer], kinds) == [problem]


def test_a_question_answered_twice_is_a_problem_at_the_second_answer():
    answers = [Answer(EB, text="First"), Answer(MC, option=1), Answer(EB, text="Second")]

    assert answer_problems(answers, KINDS) == [
        {
            "detail": f"Question {EB} is already answered at /answers/0",
            "pointer": "/answers/2/question",
        }
    ]


def test_every_problem_is_listed_not_only_the_first():
    answers = [Answer(OTHER, text="?"), Answer(MC, text="A"), Answer(MC, option=1), Answer(EB)]

    assert [problem["pointer"] for problem in answer_problems(answers, KINDS)] == [
        "/answers/0/question",
        "/answers/1/text",
        "/answers/2/question",
        "/answers/3",
    ]
