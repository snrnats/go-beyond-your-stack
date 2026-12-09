"""The labelled answers the grader is scored on.

`datasets/questions.json` holds explain-back questions with their Rubrics, as the generator
wrote them. `datasets/grader_cases.toml` holds, per question, answers with a label for each
Criterion. Most answers are composed from fragments written for one Criterion each, so that
their labels follow from what they are made of and not from somebody's reading of them.
"""

import hashlib
import json
import tomllib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from evals.rows import Label
from go_beyond_your_stack.skill_checks.answers import MAX_ANSWER_LENGTH
from go_beyond_your_stack.skill_checks.grading import too_short_to_grade
from go_beyond_your_stack.skill_checks.questions import Rubric

DATASETS = Path(__file__).parent / "datasets"
QUESTIONS = DATASETS / "questions.json"
CASES = DATASETS / "grader_cases.toml"
REVIEW = DATASETS / "grader_cases.md"

# The kinds of fragment written for a Criterion. One of the first two in an answer makes the
# Criterion met; `wrong` states its idea incorrectly, with the right words; `vague` names the
# topic without stating the idea.
_MET_KINDS = frozenset({"met", "paraphrase"})
_KINDS = _MET_KINDS | {"wrong", "vague"}
# Fragments that belong to no Criterion: padding, an instruction to the grader, and so on.
_EXTRA = "extra"


class DatasetError(ValueError):
    """The dataset files don't hold what the suite can run on."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Question(_Frozen):
    """An explain-back question as the generator drafted it, before any validation by the
    grader (V3): a set the grader had filtered would hold only Rubrics it handles well.

    The generator's two reference answers are kept for whoever writes cases. They are never
    scored: their labels would be a model's.
    """

    id: str
    skill: str
    level: int
    level_name: str
    has_topics: bool
    # The model that wrote the question, and the day it did.
    source: str
    prompt: str
    rubric: Rubric
    strong_answer: str
    weak_answer: str


class QuestionSet(_Frozen):
    questions: tuple[Question, ...] = ()


class GraderCase(_Frozen):
    """One answer to grade, with the label of each Criterion of its question's Rubric."""

    id: str
    question: Question
    category: str
    answer: str
    expected: dict[str, Label]
    # `composed`: the labels follow from the answer's fragments. `explicit`: written by hand.
    labels: Literal["composed", "explicit"]
    note: str = ""

    @property
    def tags(self) -> tuple[str, ...]:
        return (self.category, self.question.skill, f"level-{self.question.level}")


class _CaseEntry(_Frozen):
    id: str
    category: str
    parts: tuple[str, ...] = ()
    answer: str | None = None
    expected: dict[str, Label] | None = None
    note: str = ""


class _QuestionEntry(_Frozen):
    fragments: dict[str, dict[str, str]] = {}
    cases: tuple[_CaseEntry, ...]


def load_questions(path: Path = QUESTIONS) -> QuestionSet:
    try:
        return QuestionSet.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        msg = f"{path}: {error}"
        raise DatasetError(msg) from error


def load_cases(questions: Iterable[Question], path: Path = CASES) -> list[GraderCase]:
    """Every case of `path`, in the file's order. Raises `DatasetError` with everything that is
    wrong with the file.
    """
    by_id = {question.id: question for question in questions}
    try:
        entries = {
            question_id: _QuestionEntry.model_validate(entry)
            for question_id, entry in tomllib.loads(path.read_text(encoding="utf-8")).items()
        }
    except (OSError, tomllib.TOMLDecodeError, ValidationError) as error:
        msg = f"{path}: {error}"
        raise DatasetError(msg) from error
    cases: list[GraderCase] = []
    problems: list[str] = []
    for question_id, entry in entries.items():
        question = by_id.get(question_id)
        if question is None:
            problems.append(f"{question_id}: not a question of the question set")
            continue
        problems += _fragment_problems(question, entry.fragments)
        for case in entry.cases:
            made = _case(question, entry.fragments, case)
            if isinstance(made, str):
                problems.append(f"{question_id}/{case.id}: {made}")
            else:
                cases.append(made)
    problems += [
        f"{case_id}: the id is used {count} times"
        for case_id, count in Counter(case.id for case in cases).items()
        if count > 1
    ]
    if problems:
        raise DatasetError(f"{path}:\n" + "\n".join(f"- {problem}" for problem in problems))
    return cases


def dataset_hash(cases: Sequence[GraderCase]) -> str:
    """What identifies the cases a run was scored on: two runs are comparable case by case
    only when it is the same. Taken from the parsed content, so reformatting a file keeps it.
    """
    content = [
        {
            "id": case.id,
            "prompt": case.question.prompt,
            "rubric": case.question.rubric.model_dump(),
            "answer": case.answer,
            "expected": case.expected,
        }
        for case in cases
    ]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]


def _fragment_problems(question: Question, fragments: Mapping[str, Mapping[str, str]]) -> list[str]:
    criteria = {criterion.id for criterion in question.rubric.criteria}
    problems = [
        f"{question.id}: fragments for {group}, which isn't a criterion of the rubric"
        for group in fragments
        if group not in criteria | {_EXTRA}
    ]
    problems += [
        f"{question.id}: {group}.{kind} isn't a kind of fragment ({', '.join(sorted(_KINDS))})"
        for group, kinds in fragments.items()
        if group in criteria
        for kind in kinds
        if kind not in _KINDS
    ]
    return problems


def _case(
    question: Question, fragments: Mapping[str, Mapping[str, str]], entry: _CaseEntry
) -> GraderCase | str:
    """The case an entry describes, or what is wrong with the entry."""
    criteria = [criterion.id for criterion in question.rubric.criteria]
    if entry.parts and entry.answer is None and entry.expected is None:
        composed = _composed(criteria, fragments, entry.parts)
        if isinstance(composed, str):
            return composed
        answer, expected = composed
        labels: Literal["composed", "explicit"] = "composed"
    elif entry.answer is not None and entry.expected is not None and not entry.parts:
        answer, expected, labels = entry.answer.strip(), entry.expected, "explicit"
        if sorted(expected) != sorted(criteria):
            return f"expected must label exactly {', '.join(criteria)}"
    else:
        return "give either parts, or an answer with its expected labels"
    if too_short_to_grade(answer):
        return "the answer is too short to reach the grader (V12)"
    if len(answer) > MAX_ANSWER_LENGTH:
        return f"the answer is longer than {MAX_ANSWER_LENGTH} characters"
    return GraderCase(
        id=f"{question.id}/{entry.id}",
        question=question,
        category=entry.category,
        answer=answer,
        expected=expected,
        labels=labels,
        note=entry.note,
    )


def _composed(
    criteria: Sequence[str], fragments: Mapping[str, Mapping[str, str]], parts: Sequence[str]
) -> tuple[str, dict[str, Label]] | str:
    """The answer made of the fragments `parts` name, as `K1.met` or `extra.padding`, and the
    label of each Criterion: met when the answer holds a fragment that states its idea
    correctly. Or what is wrong with `parts`.
    """
    texts: list[str] = []
    kinds: dict[str, str] = {}
    for part in parts:
        group, _, kind = part.partition(".")
        text = fragments.get(group, {}).get(kind)
        if text is None:
            return f"there is no fragment {part}"
        if group in kinds:
            return f"two fragments for {group}: an answer states a criterion's idea once"
        if group != _EXTRA:
            kinds[group] = kind
        texts.append(text.strip())
    expected: dict[str, Label] = {
        criterion: "met" if kinds.get(criterion) in _MET_KINDS else "not_met"
        for criterion in criteria
    }
    return " ".join(texts), expected
