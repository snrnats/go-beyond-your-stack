"""Filling the Question Bank (V1-V4): the questions a generator drafts, which of them may be
stored, and the report of a fill. Pure.
"""

import random
from collections.abc import Iterable, Mapping, Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from go_beyond_your_stack.skill_checks.answers import MAX_ANSWER_LENGTH
from go_beyond_your_stack.skill_checks.grading import ExplainBackGrading, too_short_to_grade
from go_beyond_your_stack.skill_checks.questions import (
    KINDS,
    MultipleChoice,
    QuestionKind,
    Rubric,
)

# The most questions of one kind a single fill may ask for.
MAX_QUESTIONS = 20

# What became of one requested question (V4).
type Outcome = Literal["stored", "rejected", "error"]
# A drafted prompt, read without the whitespace around it; it may be empty until V1 is checked.
type _Prompt = Annotated[str, StringConstraints(strip_whitespace=True)]

_NO_PROMPT = "The prompt is empty"


class OptionDraft(BaseModel):
    text: str
    correct: bool
    misconception: str | None = Field(
        default=None,
        description="On a wrong option, the mistaken belief it stands for. Null on the right one.",
    )


class MultipleChoiceDraft(BaseModel):
    """An MC question as the generator writes it (V2). Only its shape is declared here: whether
    it is a question the bank can hold is `multiple_choice_of`'s to say, one draft at a time.
    """

    prompt: _Prompt
    options: list[OptionDraft]


class CriterionDraft(BaseModel):
    """A Criterion as the generator writes it: without an id, which the code gives it."""

    text: str = Field(description="One single idea a good answer states.")
    points: int


class ExplainBackDraft(BaseModel):
    """An EB question as the generator writes it (V2), with the two reference answers that V3
    tests it on. Only its shape is declared here; `rubric_of` says whether the bank can hold it.
    """

    prompt: _Prompt
    criteria: list[CriterionDraft]
    strong_answer: str = Field(description="A reference answer that meets every criterion.")
    weak_answer: str = Field(description="A reference answer that misses at least one criterion.")


class Counts(BaseModel):
    """A number of questions of each kind."""

    model_config = ConfigDict(frozen=True)

    mc: int = 0
    eb: int = 0

    def of(self, kind: QuestionKind) -> int:
        return self.mc if kind == "mc" else self.eb


class FillReport(BaseModel):
    """V4: what became of the questions one fill was asked for. Of each kind,
    `requested = stored + rejected + errors`.
    """

    model_config = ConfigDict(frozen=True)

    requested: Counts
    stored: Counts
    rejected: Counts
    errors: Counts


def _normalised(prompt: str) -> str:
    """A prompt as `repeats` compares it: case folded, with its whitespace collapsed."""
    return " ".join(prompt.casefold().split())


def _problems(error: ValidationError) -> str:
    """What a content type of `questions.py` found wrong with a draft, in a line for the log."""
    return "; ".join(
        f"{'.'.join(map(str, problem['loc']))}: {problem['msg']}" for problem in error.errors()
    )


def repeats(prompts: Sequence[str], known: Iterable[str]) -> list[bool]:
    """V2: for each drafted prompt in turn, whether it repeats one already `known`, a prompt
    the bank holds for the increment, or one drafted before it. A draft that does is rejected.

    Prompts are the same when they differ only in case and in whitespace.
    """
    seen = {_normalised(prompt) for prompt in known}
    repeated = []
    for prompt in prompts:
        repeated.append(_normalised(prompt) in seen)
        seen.add(_normalised(prompt))
    return repeated


def multiple_choice_of(draft: MultipleChoiceDraft, rng: random.Random) -> MultipleChoice | str:
    """V1: the content of a drafted MC question, its options in an order drawn from `rng`; or
    why the draft is rejected.

    The options are shuffled before anything else: a model tends to write the correct one
    first, and an option's index is its identity from then on.
    """
    options = rng.sample(draft.options, k=len(draft.options))
    if not draft.prompt:
        return _NO_PROMPT
    try:
        return MultipleChoice.model_validate(
            {"options": [option.model_dump() for option in options]}
        )
    except ValidationError as error:
        return _problems(error)


def rubric_of(draft: ExplainBackDraft) -> Rubric | str:
    """V1: the Rubric of a drafted EB question, its Criteria numbered `K1…Kn` in the order
    drafted; or why the draft is rejected.

    A draft whose reference answer no user could have graded is rejected too: one too short
    to reach the grader (V12), or longer than the longest answer taken. Such an answer can't
    show what V3 asks of it.
    """
    if not draft.prompt:
        return _NO_PROMPT
    for name, answer in (("strong", draft.strong_answer), ("weak", draft.weak_answer)):
        if too_short_to_grade(answer):
            return f"The {name} reference answer is too short to grade"
        if len(answer) > MAX_ANSWER_LENGTH:
            return f"The {name} reference answer is longer than {MAX_ANSWER_LENGTH} characters"
    try:
        return Rubric.model_validate(
            {
                "criteria": [
                    {"id": f"K{number}", **criterion.model_dump()}
                    for number, criterion in enumerate(draft.criteria, start=1)
                ]
            }
        )
    except ValidationError as error:
        return _problems(error)


def answers_correctly(question: MultipleChoice, chosen: int) -> bool:
    """V3: an MC question is kept only if an independent answer to it, the index of the option
    chosen without seeing the key, is the correct option.
    """
    return 0 <= chosen < len(question.options) and question.options[chosen].correct


def meets_every_criterion(strong: ExplainBackGrading) -> bool:
    """V3: an EB question is kept only if the grading of its strong reference answer has every
    Criterion `met`.
    """
    return all(criterion.result == "met" for criterion in strong.criteria)


def misses_a_criterion(weak: ExplainBackGrading) -> bool:
    """V3: an EB question is kept only if the grading of its weak reference answer has at least
    one Criterion `not_met`. A Criterion the grader couldn't assess is not a miss.
    """
    return any(criterion.result == "not_met" for criterion in weak.criteria)


def nothing_assessed(grading: ExplainBackGrading) -> bool:
    """A grading with every Criterion `not_assessed` says nothing about the question: the
    grader's output was unusable (V11). It counts as a failed call, not as a failed validation.
    """
    return all(criterion.result == "not_assessed" for criterion in grading.criteria)


def fill_report(
    requested: Counts, outcomes: Mapping[QuestionKind, Sequence[Outcome]]
) -> FillReport:
    """V4: the report of a fill that was asked for `requested` questions and has `outcomes`,
    one for each question the generator drafted.

    A requested question with no outcome is an error: the generator's call failed, or it wrote
    fewer questions than asked. So every requested question is stored, rejected or an error.

    Raises `ValueError` for more outcomes of a kind than questions requested.
    """
    for kind in KINDS:
        drafted = len(outcomes.get(kind, ()))
        if drafted > requested.of(kind):
            msg = f"{drafted} {kind} outcomes for {requested.of(kind)} requested questions"
            raise ValueError(msg)
    stored, rejected = _count(outcomes, "stored"), _count(outcomes, "rejected")
    errors = Counts(
        mc=requested.mc - stored.mc - rejected.mc, eb=requested.eb - stored.eb - rejected.eb
    )
    return FillReport(requested=requested, stored=stored, rejected=rejected, errors=errors)


def _count(outcomes: Mapping[QuestionKind, Sequence[Outcome]], outcome: Outcome) -> Counts:
    return Counts(
        mc=outcomes.get("mc", ()).count(outcome), eb=outcomes.get("eb", ()).count(outcome)
    )
