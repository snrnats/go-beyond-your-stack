"""Questions of the Question Bank: what a stored question holds (V1) and which ones a Skill
Check serves (V6). Pure.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

type QuestionKind = Literal["mc", "eb"]

# The order a Skill Check serves its questions in: multiple choice, then explain-back.
KINDS: tuple[QuestionKind, ...] = ("mc", "eb")

# A text someone reads: kept without the whitespace around it, and never empty.
type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Content(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Option(_Content):
    """One option of a multiple-choice question. A wrong option names the misconception it
    stands for; the correct one has none (V1).
    """

    text: Text
    correct: bool
    misconception: Text | None = None

    @model_validator(mode="after")
    def _only_a_wrong_option_has_a_misconception(self) -> Self:
        if self.correct and self.misconception is not None:
            msg = "The correct option has no misconception"
            raise ValueError(msg)
        if not self.correct and self.misconception is None:
            msg = "A wrong option needs its misconception"
            raise ValueError(msg)
        return self


class MultipleChoice(_Content):
    """The content of an MC question: 4 different options, exactly one of them correct (V1).

    An option's index in `options` is its identity.
    """

    options: tuple[Option, ...] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def _exactly_one_option_is_correct(self) -> Self:
        if sum(option.correct for option in self.options) != 1:
            msg = "Exactly one option must be correct"
            raise ValueError(msg)
        return self

    @model_validator(mode="after")
    def _the_options_differ(self) -> Self:
        if len({option.text.casefold() for option in self.options}) != len(self.options):
            msg = "The options must have different texts"
            raise ValueError(msg)
        return self


class Criterion(_Content):
    """One single idea of a Rubric, worth a whole number of points, at least 1 (V1)."""

    id: str
    text: Text
    points: int = Field(ge=1, strict=True)


class Rubric(_Content):
    """The content of an EB question: 3-5 Criteria with the ids `K1…Kn`, in that order (V1)."""

    criteria: tuple[Criterion, ...] = Field(min_length=3, max_length=5)

    @model_validator(mode="after")
    def _criteria_are_numbered_from_k1(self) -> Self:
        ids = [criterion.id for criterion in self.criteria]
        expected = [f"K{number}" for number in range(1, len(ids) + 1)]
        if ids != expected:
            msg = f"Criterion ids must be {', '.join(expected)}"
            raise ValueError(msg)
        return self


@dataclass(frozen=True)
class CheckLength:
    """The service-wide check length: how many questions of each kind a Skill Check has."""

    mc: int
    eb: int

    def of(self, kind: QuestionKind) -> int:
        return self.mc if kind == "mc" else self.eb


@dataclass(frozen=True)
class SelectedQuestion:
    """A question picked for a Skill Check; `repeat` when the user was served it before."""

    id: UUID
    repeat: bool


class NoQuestionsError(Exception):
    """V6: the bank is short of questions for a Skill Check, with the problem code to answer
    it with.
    """

    code = "no-questions"

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


def select_questions(
    bank: Mapping[QuestionKind, Collection[UUID]],
    last_served: Mapping[UUID, datetime],
    length: CheckLength,
) -> list[SelectedQuestion]:
    """V6: the questions of a new Skill Check, the MC ones first, then the EB ones.

    `bank` holds the ids of the increment's banked questions by kind. `last_served` gives, for
    each question the user was served in any earlier Skill Check, when the latest of those
    checks started. Per kind, the questions never served come first, by id; then the least
    recently served ones (ties by id), each a repeat. The same bank and history always give the
    same questions, and no question twice.

    Raises `NoQuestionsError` when the bank holds fewer questions of a kind than `length` needs.
    """
    selected: list[SelectedQuestion] = []
    for kind in KINDS:
        banked = set(bank.get(kind, ()))
        needed = length.of(kind)
        if len(banked) < needed:
            detail = (
                f"The Question Bank holds {len(banked)} {kind.upper()} question(s) for this"
                f" increment; a skill check needs {needed}"
            )
            raise NoQuestionsError(detail)
        unseen = sorted(banked - last_served.keys())
        seen = sorted(
            banked & last_served.keys(), key=lambda question: (last_served[question], question)
        )
        picks = [SelectedQuestion(question, repeat=False) for question in unseen]
        picks += [SelectedQuestion(question, repeat=True) for question in seen]
        selected += picks[:needed]
    return selected
