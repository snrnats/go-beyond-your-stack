"""The answers a User submits to a Skill Check (api.md §3.4): what makes them valid. Pure."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from go_beyond_your_stack.problems import json_pointer
from go_beyond_your_stack.skill_checks.questions import QuestionKind

# The longest explain-back answer taken, in characters: several times a thorough one.
MAX_ANSWER_LENGTH = 10_000
# A multiple-choice question has 4 options (V1); an option's index is its identity.
OPTIONS = range(4)


@dataclass(frozen=True)
class Answer:
    """The answer to one question: the index of the chosen `option` of a multiple-choice
    one, or the `text` of an explain-back one.
    """

    question: UUID
    option: int | None = None
    text: str | None = None


def answer_problems(
    answers: Sequence[Answer], kinds: Mapping[UUID, QuestionKind]
) -> list[dict[str, str]]:
    """Every problem in submitted answers, each with its JSON Pointer in the request body.

    `kinds` gives the kind of each question the Skill Check served. A question must be one of
    them and answered at most once, with one of its 4 options when it is multiple choice and a
    text when it is explain-back. Questions may be left out: an unanswered one scores 0 (V12).
    """
    problems = []
    first_index: dict[UUID, int] = {}
    for index, answer in enumerate(answers):
        here = ["answers", index]
        kind = kinds.get(answer.question)
        if kind is None:
            detail = f"Question {answer.question} is not in this skill check"
            problems.append({"detail": detail, "pointer": json_pointer([*here, "question"])})
            continue
        first = first_index.setdefault(answer.question, index)
        if first != index:
            at = json_pointer(["answers", first])
            detail = f"Question {answer.question} is already answered at {at}"
            problems.append({"detail": detail, "pointer": json_pointer([*here, "question"])})
        if kind == "mc":
            problem = _multiple_choice_problem(answer, here)
        else:
            problem = _explain_back_problem(answer, here)
        if problem is not None:
            problems.append(problem)
    return problems


def _multiple_choice_problem(answer: Answer, here: list[str | int]) -> dict[str, str] | None:
    """What is wrong with the answer to a multiple-choice question, if anything."""
    if answer.text is not None:
        detail = "A multiple-choice question takes an option, not a text"
        return {"detail": detail, "pointer": json_pointer([*here, "text"])}
    if answer.option is None:
        detail = "A multiple-choice question needs an option"
        return {"detail": detail, "pointer": json_pointer(here)}
    if answer.option not in OPTIONS:
        detail = f"An option is a number from {OPTIONS[0]} to {OPTIONS[-1]}"
        return {"detail": detail, "pointer": json_pointer([*here, "option"])}
    return None


def _explain_back_problem(answer: Answer, here: list[str | int]) -> dict[str, str] | None:
    """What is wrong with the answer to an explain-back question, if anything."""
    if answer.option is not None:
        detail = "An explain-back question takes a text, not an option"
        return {"detail": detail, "pointer": json_pointer([*here, "option"])}
    if answer.text is None:
        detail = "An explain-back question needs a text"
        return {"detail": detail, "pointer": json_pointer(here)}
    if "\x00" in answer.text:
        # PostgreSQL can't store it in a text column.
        detail = "A text can't contain the NUL character (U+0000)"
        return {"detail": detail, "pointer": json_pointer([*here, "text"])}
    return None
