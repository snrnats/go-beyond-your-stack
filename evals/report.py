"""The report of a run, and of one run against another, as Markdown.

Every number is worked out from the run's rows here: nothing is read from a stored total.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from evals.metrics import (
    METRICS,
    QUALITY,
    REPEAT_AGREEMENT_TARGET,
    Metric,
    Tally,
    by_category,
    by_question,
    constant_grader_accuracy,
    percentiles,
    tally,
    value,
    wrong_criteria,
)
from evals.pricing import cost_usd
from evals.rows import ErrorRow, Row
from evals.stats import difference, estimate
from evals.store import RunConfig

_CATEGORY_METRICS = QUALITY[:4]
_MOST_WRONG_CASES = 40


@dataclass(frozen=True)
class Comparison:
    """The report of run B against run A, and the quality metrics B is worse on."""

    text: str
    worse: tuple[str, ...]


def summary(config: RunConfig, rows: Sequence[Row], errors: Sequence[ErrorRow]) -> str:
    """The report of one run."""
    counts = tally(rows, cost_usd)
    clusters = by_question(rows, cost_usd)
    lines = [f"# Grader eval: {config.label}", "", _described(config, rows), ""]
    lines += [
        "## Quality",
        "",
        "| Metric | Value | 95% interval | What it counts |",
        "|---|---|---|---|",
    ]
    for metric in QUALITY:
        found = estimate(metric, clusters)
        cells = (
            (
                _show(metric, found.value),
                f"{_show(metric, found.low)} to {_show(metric, found.high)}",
            )
            if found
            else ("n/a", "")
        )
        lines.append(f"| `{metric.name}` | {cells[0]} | {cells[1]} | {metric.meaning} |")
    lines += ["", _repeat_agreement(counts)]
    if constant := constant_grader_accuracy(rows):
        lines.append(
            f'Constant graders on these labels: always "met" scores {constant[0]:.1%}'
            f' accuracy, never "met" {constant[1]:.1%}.'
        )
    lines += ["", "## Cost and speed", "", *_performance(rows, counts)]
    lines += ["", "## By category", "", *_categories(rows)]
    lines += ["", "## Not scored", "", *_not_scored(config, rows, errors, counts)]
    lines += ["", "## What the grader got wrong", "", *_wrong(rows)]
    return "\n".join(lines) + "\n"


def comparison(
    a: tuple[RunConfig, Sequence[Row]], b: tuple[RunConfig, Sequence[Row]]
) -> Comparison:
    """Run B against run A, on the answers both graded."""
    (config_a, all_a), (config_b, all_b) = a, b
    shared = {row.case_id for row in all_a} & {row.case_id for row in all_b}
    rows_a = [row for row in all_a if row.case_id in shared]
    rows_b = [row for row in all_b if row.case_id in shared]
    lines = [
        f"# Grader eval: {config_b.label} against {config_a.label}",
        "",
        f"- A: {_described(config_a, rows_a)}",
        f"- B: {_described(config_b, rows_b)}",
        f"- Compared on the {len(shared)} answers both runs graded.",
    ]
    if config_a.dataset_hash != config_b.dataset_hash:
        lines.append("- **The two runs used different versions of the dataset.**")
    lines += [
        "",
        "| Metric | A | B | Change | 95% interval of the change | B is |",
        "|---|---|---|---|---|---|",
    ]
    clusters_a, clusters_b = by_question(rows_a, cost_usd), by_question(rows_b, cost_usd)
    worse: list[str] = []
    for metric in METRICS:
        found = difference(metric, clusters_a, clusters_b)
        if found is None:
            lines.append(f"| `{metric.name}` | n/a | n/a | | | |")
            continue
        if found.verdict == "worse" and metric in QUALITY:
            worse.append(metric.name)
        verdict = f"**{found.verdict}**" if found.verdict != "within noise" else found.verdict
        lines.append(
            f"| `{metric.name}` | {_show(metric, found.a)} | {_show(metric, found.b)}"
            f" | {_change(metric, found.change)}"
            f" | {_change(metric, found.low)} to {_change(metric, found.high)} | {verdict} |"
        )
    lines += [
        "",
        (
            '"Better" and "worse" mean the whole interval of the change is on one side of zero.'
            " The interval comes from redrawing the questions, the same ones for both runs."
        ),
        "",
        "## Answers graded differently",
        "",
        *_changed(rows_a, rows_b),
    ]
    return Comparison("\n".join(lines) + "\n", tuple(worse))


def _described(config: RunConfig, rows: Sequence[Row]) -> str:
    answers = len({row.case_id for row in rows})
    served = ", ".join(sorted({row.model for row in rows if row.model})) or "nothing"
    dirty = ", with uncommitted changes" if config.git_dirty else ""
    return (
        f"`{config.model}` (answered by {served}), effort {config.effort or 'the model default'},"
        f" {answers} answers x {config.reps} reps, dataset `{config.dataset_hash}`,"
        f" prompt `{config.prompt_hash}`, commit `{config.git_commit}`{dirty}"
    )


def _repeat_agreement(counts: Tally) -> str:
    repeated = counts["answers_repeated"]
    if not repeated:
        return "Repeat agreement (AV11) needs a run with `--reps 2` or more."
    share = counts["answers_agreeing"] / repeated
    held = "met" if share >= REPEAT_AGREEMENT_TARGET else "**not met**"
    return (
        f"AV11 asks that at least {REPEAT_AGREEMENT_TARGET:.0%} of answers get the same result"
        f" when graded again: {share:.1%} of {repeated:.0f} did, so it is {held}."
    )


def _performance(rows: Sequence[Row], counts: Tally) -> list[str]:
    if not rows:
        return ["No rows."]
    model_seconds = percentiles([row.model_seconds for row in rows])
    wall_seconds = percentiles([row.wall_seconds for row in rows])
    lines = ["| | Mean per answer | Median | 95th percentile |", "|---|---|---|---|"]
    lines.append(
        f"| Model seconds | {counts['model_seconds'] / counts['rows']:.1f}"
        f" | {_seconds(model_seconds, 0)} | {_seconds(model_seconds, 1)} |"
    )
    mean_wall = sum(row.wall_seconds for row in rows) / len(rows)
    lines.append(
        f"| Seconds with retries and waits | {mean_wall:.1f}"
        f" | {_seconds(wall_seconds, 0)} | {_seconds(wall_seconds, 1)} |"
    )
    lines.append(f"| Input tokens | {counts['input_tokens'] / counts['rows']:.0f} | | |")
    lines.append(f"| Output tokens | {counts['output_tokens'] / counts['rows']:.0f} | | |")
    priced = counts["rows_priced"]
    if priced:
        lines.append(f"| Cost | ${counts['cost_usd'] / priced:.4f} | | |")
        lines += ["", f"The run's {priced:.0f} priced rows cost ${counts['cost_usd']:.2f} in all."]
    else:
        lines += ["", "No price is known for the model that answered, so no cost is shown."]
    calls = sum(row.attempts for row in rows)
    failed = sum(row.failed_attempts for row in rows)
    lines.append(f"The rows took {calls} model calls, {failed} of which failed and were retried.")
    return lines


def _categories(rows: Sequence[Row]) -> list[str]:
    header = " | ".join(f"`{metric.name}`" for metric in _CATEGORY_METRICS)
    lines = [f"| Category | Answers | {header} |", "|---|---|" + "---|" * len(_CATEGORY_METRICS)]
    for category, counts in by_category(rows, cost_usd).items():
        cells = " | ".join(
            _show(metric, found) if (found := value(metric, counts)) is not None else "n/a"
            for metric in _CATEGORY_METRICS
        )
        lines.append(f"| {category} | {counts['answers']:.0f} | {cells} |")
    return lines


def _not_scored(
    config: RunConfig, rows: Sequence[Row], errors: Sequence[ErrorRow], counts: Tally
) -> list[str]:
    done = {(row.case_id, row.rep) for row in rows}
    cases = {row.case_id for row in rows} | {error.case_id for error in errors}
    missing = sum((case, rep) not in done for case in cases for rep in range(config.reps))
    lines = [
        (
            f"- Cut off at the output limit: {counts['truncated']:.0f}."
            f" Refused by the provider: {counts['refused']:.0f}."
            " Both are left out of the quality metrics."
        ),
    ]
    failures = Counter(error.failure for error in errors)
    if failures:
        listed = ", ".join(f"{count} {failure}" for failure, count in sorted(failures.items()))
        lines.append(f"- Attempts that gave nothing to score: {listed}.")
    else:
        lines.append("- No attempt failed.")
    lines.append(
        f"- **{missing} (answer, rep) pairs have no row.** Run the same command again to grade"
        " them."
        if missing
        else "- Every (answer, rep) pair of the cases run has a row."
    )
    return lines


def _wrong(rows: Sequence[Row]) -> list[str]:
    wrong = wrong_criteria(rows)
    if not wrong:
        return ["Nothing."]
    lines = [
        f"- `{case}`: " + "; ".join(f"{what} ({count}x)" for what, count in sorted(found.items()))
        for case, found in list(wrong.items())[:_MOST_WRONG_CASES]
    ]
    if len(wrong) > _MOST_WRONG_CASES:
        lines.append(f"- … and {len(wrong) - _MOST_WRONG_CASES} more cases.")
    return lines


def _changed(rows_a: Sequence[Row], rows_b: Sequence[Row]) -> list[str]:
    wrong_a, wrong_b = wrong_criteria(rows_a), wrong_criteria(rows_b)
    lines = []
    for case in sorted(wrong_a.keys() | wrong_b.keys()):
        in_a, in_b = wrong_a.get(case, Counter()), wrong_b.get(case, Counter())
        if in_a != in_b:
            lines.append(f"- `{case}`: A {_errors(in_a)}; B {_errors(in_b)}")
    return lines[:_MOST_WRONG_CASES] or ["None: both runs made the same mistakes."]


def _errors(wrong: Counter[str]) -> str:
    return ", ".join(f"{what} ({count}x)" for what, count in sorted(wrong.items())) or "right"


def _seconds(found: tuple[float, float] | None, index: int) -> str:
    return f"{found[index]:.1f}" if found else "n/a"


def _show(metric: Metric, number: float) -> str:
    match metric.unit:
        case "share":
            return f"{number:.1%}"
        case "score":
            return f"{number:.3f}"
        case "seconds":
            return f"{number:.1f} s"
        case "tokens":
            return f"{number:.0f}"
        case "usd":
            return f"${number:.4f}"


def _change(metric: Metric, number: float) -> str:
    match metric.unit:
        case "share":
            return f"{number * 100:+.1f} pt"
        case "score":
            return f"{number:+.3f}"
        case "seconds":
            return f"{number:+.1f} s"
        case "tokens":
            return f"{number:+.0f}"
        case "usd":
            return f"{'-' if number < 0 else '+'}${abs(number):.4f}"
