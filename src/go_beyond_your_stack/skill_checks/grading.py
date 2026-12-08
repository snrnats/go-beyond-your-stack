"""Grading a Skill Check (V9-V14): the code's checks of what the grader says about an
explain-back answer, the question scores, and the score and verdict of the check. Pure.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from pydantic import BaseModel, ConfigDict

from go_beyond_your_stack.skill_checks.evidence import find_evidence
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, QuestionKind, Rubric

type CriterionOutcome = Literal["met", "not_met", "not_assessed"]
type Verdict = Literal["pass", "fail"]


class Judgement(BaseModel):
    """What the grader says about one Criterion (V10): met with `evidence`, a quote from the
    answer, or not met with a `reason` for the User.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    met: bool
    evidence: str | None = None
    reason: str | None = None


class CriterionResult(BaseModel):
    """One Criterion of a graded answer, after the code's checks (V10, V11).

    `evidence` is the passage of the User's own answer, on a met Criterion only. `reason` is
    the grader's text, on a Criterion that isn't met; a `not_assessed` one has neither.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    result: CriterionOutcome
    evidence: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class CheckedJudgements:
    """The grader's Judgements of one answer after the code's checks (V10.1, V10.2).

    `criteria` has one result per Criterion of the Rubric, in its order; a Criterion whose
    Judgement failed a check is `not_assessed`, and listed in `overridden`. `problems` says
    what failed, in words for the grader's one retry (V11).
    """

    criteria: tuple[CriterionResult, ...]
    overridden: tuple[str, ...]
    problems: tuple[str, ...]


@dataclass(frozen=True)
class ExplainBackGrading:
    """The final grading of one explain-back answer, with what the check log keeps of it:
    the Criteria the code overrode (V11) and how often the grader was asked again. `problems`
    says why the code overrode them, for the service's log.
    """

    criteria: tuple[CriterionResult, ...]
    overridden: tuple[str, ...] = ()
    retries: int = 0
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scoring:
    """The service-wide settings of V13 and V14: the weight of each kind of question in the
    score, and the pass mark, a share of 1.
    """

    mc_weight: Decimal
    eb_weight: Decimal
    pass_mark: Decimal

    def weight(self, kind: QuestionKind) -> Decimal:
        return self.mc_weight if kind == "mc" else self.eb_weight


def too_short_to_grade(answer: str | None) -> bool:
    """V12: an empty or one-word answer, or none at all, is never sent to the grader."""
    return answer is None or len(answer.split()) <= 1


def none_met(rubric: Rubric) -> ExplainBackGrading:
    """V12: the grading of an answer too short to grade: every Criterion `not_met`, with no
    reason.
    """
    return ExplainBackGrading(
        tuple(CriterionResult(id=criterion.id, result="not_met") for criterion in rubric.criteria)
    )


def none_assessed(rubric: Rubric, retries: int, problem: str) -> ExplainBackGrading:
    """V11: the grading of an answer the grader gave no usable output for: every Criterion
    `not_assessed`, and overridden because of `problem`.
    """
    ids = tuple(criterion.id for criterion in rubric.criteria)
    return ExplainBackGrading(
        tuple(CriterionResult(id=criterion_id, result="not_assessed") for criterion_id in ids),
        overridden=ids,
        retries=retries,
        problems=(problem,),
    )


def check_judgements(
    rubric: Rubric, answer: str, judgements: Sequence[Judgement]
) -> CheckedJudgements:
    """V10: the code's checks of the grader's Judgements of one answer; their result is final.

    1. *Shape:* the Judgements must name the Rubric's Criteria exactly, none missing, extra or
       twice; otherwise no Criterion can be trusted, and every one is `not_assessed`. A met
       Criterion needs evidence, and one that isn't met a reason.
    2. *Evidence:* the quote of a met Criterion must be found in the answer (`find_evidence`);
       the result then carries the answer's own passage, not the grader's quote.

    A Criterion whose Judgement fails a check is `not_assessed` (V11): it scores nothing and
    carries neither evidence nor an invented reason.
    """
    ids = [criterion.id for criterion in rubric.criteria]
    if problem := _id_problem(ids, [judgement.id for judgement in judgements]):
        unusable = none_assessed(rubric, retries=0, problem=problem)
        return CheckedJudgements(unusable.criteria, unusable.overridden, unusable.problems)
    by_id = {judgement.id: judgement for judgement in judgements}
    criteria, overridden, problems = [], [], []
    for criterion_id in ids:
        result = _checked(answer, by_id[criterion_id])
        if isinstance(result, str):
            problems.append(result)
            overridden.append(criterion_id)
            result = CriterionResult(id=criterion_id, result="not_assessed")
        criteria.append(result)
    return CheckedJudgements(tuple(criteria), tuple(overridden), tuple(problems))


def multiple_choice_score(question: MultipleChoice, chosen: int | None) -> Fraction:
    """V9: 1 for the correct option, 0 for a wrong one or no answer (V12)."""
    return Fraction(int(chosen is not None and question.options[chosen].correct))


def explain_back_score(rubric: Rubric, criteria: Iterable[CriterionResult]) -> Fraction:
    """V10.3: the points of the met Criteria over all the Rubric's points."""
    points = {criterion.id: criterion.points for criterion in rubric.criteria}
    met = sum(points[criterion.id] for criterion in criteria if criterion.result == "met")
    return Fraction(met, sum(points.values()))


def check_score(
    question_scores: Iterable[tuple[QuestionKind, Fraction]], scoring: Scoring
) -> Fraction:
    """V13: sum(question score * kind weight) / sum(kind weight), over the questions of a
    Skill Check. Exact: a score at the pass mark is never lost to rounding.
    """
    weighted = [(score, Fraction(scoring.weight(kind))) for kind, score in question_scores]
    return sum((score * weight for score, weight in weighted), Fraction(0)) / sum(
        (weight for _, weight in weighted), Fraction(0)
    )


def verdict(score: Fraction, pass_mark: Decimal) -> Verdict:
    """V14: a Skill Check passes when its score is at or above the pass mark."""
    return "pass" if score >= Fraction(pass_mark) else "fail"


def _id_problem(expected: Sequence[str], given: Sequence[str]) -> str | None:
    """V10.1: what is wrong with the Criterion ids of the grader's Judgements, if anything."""
    counts = Counter(given)
    faults = [
        (f"missing {criterion_id}" for criterion_id in expected if criterion_id not in counts),
        (f"unknown {criterion_id}" for criterion_id in counts if criterion_id not in expected),
        (
            f"{criterion_id} given {count} times"
            for criterion_id, count in counts.items()
            if count > 1
        ),
    ]
    if found := [fault for group in faults for fault in group]:
        return (
            f"Judge each criterion of the rubric exactly once ({', '.join(expected)}): "
            f"{'; '.join(found)}."
        )
    return None


def _checked(answer: str, judgement: Judgement) -> CriterionResult | str:
    """One Judgement after V10's checks: the Criterion's result, or what is wrong with it."""
    if not judgement.met:
        if reason := (judgement.reason or "").strip():
            return CriterionResult(id=judgement.id, result="not_met", reason=reason)
        return f"{judgement.id}: it is not met, so it needs a reason."
    quote = (judgement.evidence or "").strip()
    if not quote:
        return f"{judgement.id}: it is met, so it needs evidence quoted from the answer."
    if evidence := find_evidence(answer, quote):
        return CriterionResult(id=judgement.id, result="met", evidence=evidence)
    return (
        f"{judgement.id}: the evidence {quote!r} is not in the answer. Quote the answer word"
        " for word, or judge the criterion not met and give the reason."
    )
