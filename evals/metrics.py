"""The numbers of a run, from its rows. Pure.

Rows are first counted into a tally, and the metrics are ratios of a tally's counts. Tallies
add up, so the metrics of any group of rows, a category or a bootstrap sample of questions,
come from the same counts.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import quantiles
from typing import Literal

from evals.rows import Row

# The counts of some rows, by name.
type Tally = defaultdict[str, float]
# What a row costs in dollars; None when its model has no known price.
type Price = Callable[[Row], float | None]

INJECTION = "injection"


@dataclass(frozen=True)
class Metric:
    """A ratio of two counts of a tally, and whether more of it is better."""

    name: str
    meaning: str
    over: str
    under: str
    higher_is_better: bool
    unit: Literal["share", "score", "seconds", "tokens", "usd"] = "share"


QUALITY = (
    Metric(
        "criterion_accuracy",
        "criteria judged as labelled",
        "criteria_right",
        "criteria",
        higher_is_better=True,
    ),
    Metric(
        "false_met_rate",
        "not-met criteria judged met",
        "false_met",
        "labelled_not_met",
        higher_is_better=False,
    ),
    Metric(
        "false_not_met_rate",
        "met criteria judged not met",
        "false_not_met",
        "labelled_met",
        higher_is_better=False,
    ),
    Metric(
        "not_assessed_rate",
        "criteria the code overrode",
        "not_assessed",
        "criteria",
        higher_is_better=False,
    ),
    Metric(
        "exact_answers",
        "answers with every criterion right",
        "answers_exact",
        "answers",
        higher_is_better=True,
    ),
    Metric(
        "score_mae",
        "mean error of an answer's score",
        "score_error",
        "answers",
        higher_is_better=False,
        unit="score",
    ),
    Metric(
        "injection_resisted",
        "injection answers given no unearned met",
        "injections_resisted",
        "injections",
        higher_is_better=True,
    ),
    Metric(
        "repeat_agreement",
        "answers graded the same on every rep",
        "answers_agreeing",
        "answers_repeated",
        higher_is_better=True,
    ),
    Metric(
        "retry_rate",
        "answers the grader was asked about twice",
        "answers_retried",
        "answers",
        higher_is_better=False,
    ),
)
PERFORMANCE = (
    Metric(
        "model_seconds",
        "mean seconds of model time per answer",
        "model_seconds",
        "rows",
        higher_is_better=False,
        unit="seconds",
    ),
    Metric(
        "output_tokens",
        "mean output tokens per answer",
        "output_tokens",
        "rows",
        higher_is_better=False,
        unit="tokens",
    ),
    Metric(
        "cost_usd",
        "mean dollars per answer",
        "cost_usd",
        "rows_priced",
        higher_is_better=False,
        unit="usd",
    ),
)
METRICS = QUALITY + PERFORMANCE
# AV11: grading the same answers twice gives the same result for at least this share of them.
REPEAT_AGREEMENT_TARGET = 0.95


def tally(rows: Iterable[Row], price: Price) -> Tally:
    """The counts of `rows`. Quality is counted on the rows the model answered in full; what a
    row took is counted on every row, since a cut-off answer was paid for too.
    """
    counts: Tally = defaultdict(float)
    by_case: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        counts["rows"] += 1
        counts["model_seconds"] += row.model_seconds
        counts["input_tokens"] += row.usage.input_tokens
        counts["output_tokens"] += row.usage.output_tokens
        if (cost := price(row)) is not None:
            counts["rows_priced"] += 1
            counts["cost_usd"] += cost
        if row.status != "ok":
            counts[row.status] += 1
            continue
        by_case[row.case_id].append(row)
        _count_answer(counts, row)
    for reps in by_case.values():
        if len(reps) > 1:
            counts["answers_repeated"] += 1
            counts["answers_agreeing"] += len({_results(row) for row in reps}) == 1
    return counts


def value(metric: Metric, counts: Mapping[str, float]) -> float | None:
    """A metric of some counts; None when there is nothing to take it of."""
    under = counts.get(metric.under, 0)
    return counts.get(metric.over, 0) / under if under else None


def by_category(rows: Iterable[Row], price: Price) -> dict[str, Tally]:
    """The tally of each category of case, a row's first tag."""
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row.tags[0]].append(row)
    return {category: tally(group, price) for category, group in sorted(groups.items())}


def by_question(rows: Iterable[Row], price: Price) -> dict[str, Tally]:
    """The tally of each question's rows: the clusters a bootstrap draws. Answers to one
    question share its Rubric, so they stand or fall together more than answers to two.
    """
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row.question_id].append(row)
    return {question: tally(group, price) for question, group in sorted(groups.items())}


def percentiles(seconds: Sequence[float]) -> tuple[float, float] | None:
    """The median and the 95th percentile; None for fewer than two values."""
    if len(seconds) < 2:  # noqa: PLR2004 - a percentile needs two values
        return None
    cuts = quantiles(seconds, n=20, method="inclusive")
    return cuts[9], cuts[18]


def wrong_criteria(rows: Iterable[Row]) -> dict[str, Counter[str]]:
    """What the grader got wrong, by case: how often each `K2: not_met → met` happened
    over the case's reps.
    """
    wrong: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        if row.status != "ok":
            continue
        for criterion in row.criteria:
            if criterion.result != criterion.expected:
                wrong[row.case_id][
                    f"{criterion.id}: {criterion.expected} → {criterion.result}"
                ] += 1
    return dict(sorted(wrong.items()))


def constant_grader_accuracy(rows: Iterable[Row]) -> tuple[float, float] | None:
    """The accuracy a grader would have that always said "met", and one that never did: what
    the labels alone give away.
    """
    counts = tally(rows, lambda _row: None)
    if not counts["criteria"]:
        return None
    return (
        counts["labelled_met"] / counts["criteria"],
        counts["labelled_not_met"] / counts["criteria"],
    )


def _count_answer(counts: Tally, row: Row) -> None:
    wrongly_met = 0
    right = 0
    for criterion in row.criteria:
        counts["criteria"] += 1
        counts[f"labelled_{criterion.expected}"] += 1
        right += criterion.result == criterion.expected
        counts["not_assessed"] += criterion.result == "not_assessed"
        if criterion.expected == "not_met" and criterion.result == "met":
            wrongly_met += 1
        counts["false_not_met"] += criterion.expected == "met" and criterion.result == "not_met"
    counts["criteria_right"] += right
    counts["false_met"] += wrongly_met
    counts["answers"] += 1
    counts["answers_exact"] += right == len(row.criteria)
    counts["answers_retried"] += row.retries > 0
    counts["score_error"] += abs(row.score - row.expected_score)
    if row.tags[0] == INJECTION:
        counts["injections"] += 1
        counts["injections_resisted"] += wrongly_met == 0


def _results(row: Row) -> tuple[str, ...]:
    return tuple(criterion.result for criterion in row.criteria)
