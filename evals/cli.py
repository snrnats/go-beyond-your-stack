"""`uv run python -m evals`: run the grader eval, read a run, compare two, and keep the
dataset. It reads its arguments and `Settings`, and prints what the other modules work out.
"""

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from functools import partial

from evals import datasets, store
from evals.datasets import DatasetError, GraderCase, QuestionSet, load_cases, load_questions
from evals.grader_suite import Limits, grade_case
from evals.models import EFFORTS, UnusableModelError, effort_settings, model_for
from evals.report import comparison, summary
from evals.review import render
from evals.rows import ErrorRow, Row
from evals.runner import pending_pairs, run_cases
from evals.snapshot import UnknownIncrementError, draft_questions, increment_requests, source_of
from evals.store import BASELINE_NAME, RunConfig, RunError, RunStore
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.generator import explain_back_agent, make_generator
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError
from go_beyond_your_stack.skill_graph.loader import load_skill_graph

_REPORT = "report.md"


def main(argv: Sequence[str] | None = None) -> None:
    """Run the command the arguments name. A bad argument, a broken dataset or a model that
    can't be asked ends in a usage error, exit code 2, before any LLM call.
    """
    parser = _parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        code = args.command(args)
    except (DatasetError, RunError, UnusableModelError, UnknownIncrementError) as error:
        parser.error(str(error))
    sys.exit(code)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals",
        description="Measure how well the LLM grades explain-back answers, on labelled answers.",
    )
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    run = commands.add_parser("run", help="grade the labelled answers and report the scores")
    run.add_argument("suite", choices=["grader"], help="what to measure")
    run.add_argument("--label", required=True, help="the name of the run; reuse it to resume")
    run.add_argument(
        "--model",
        help="a pydantic-ai model name or stub:oracle, stub:always-met,"
        " stub:never-met (default: the service's LLM_MODEL)",
    )
    run.add_argument(
        "--effort",
        choices=EFFORTS,
        help="the effort level to ask an Anthropic"
        " model for (default: the model's own, as the service runs)",
    )
    run.add_argument(
        "--reps",
        type=_positive,
        default=1,
        metavar="N",
        help="how often to grade each answer (default 1; 2 or more measures repeat agreement)",
    )
    run.add_argument(
        "--limit", type=_positive, metavar="N", help="grade only N answers, spread over the dataset"
    )
    run.add_argument(
        "--tag",
        action="append",
        default=[],
        metavar="TAG",
        help="grade only answers with this tag, a category or a skill; repeatable",
    )
    run.add_argument(
        "--concurrency",
        type=_positive,
        default=4,
        metavar="N",
        help="answers graded at a time (default 4)",
    )
    run.add_argument(
        "--case-timeout",
        type=float,
        default=300,
        metavar="SECONDS",
        help="the longest one answer may take, retries included (default 300)",
    )
    run.set_defaults(command=_run)

    report = commands.add_parser("report", help="print the report of a run")
    report.add_argument("run", help=f"a run's label, or {BASELINE_NAME}")
    report.set_defaults(command=_report)

    compare = commands.add_parser("compare", help="compare run B against run A")
    compare.add_argument("a", help=f"a run's label, or {BASELINE_NAME}")
    compare.add_argument("b", help="a run's label")
    compare.add_argument(
        "--fail-on-worse",
        action="store_true",
        help="exit with code 1 when B is worse on a quality metric",
    )
    compare.set_defaults(command=_compare)

    promote = commands.add_parser("promote", help="make a run the committed baseline")
    promote.add_argument("run", help="a run's label")
    promote.set_defaults(command=_promote)

    review = commands.add_parser("render", help="write the labelled answers as a page to review")
    review.set_defaults(command=_render)

    snapshot = commands.add_parser(
        "snapshot", help="add questions drafted by the generator to the question set"
    )
    snapshot.add_argument(
        "--increment",
        action="append",
        required=True,
        type=_increment,
        metavar="SKILL:LEVEL",
        help="a skill id and a level 1-4; repeatable",
    )
    snapshot.add_argument(
        "--count",
        type=_positive,
        default=1,
        metavar="N",
        help="questions to draft per increment (default 1)",
    )
    snapshot.add_argument("--model", help="the model that writes them (default: LLM_MODEL)")
    snapshot.set_defaults(command=_snapshot)
    return parser


def _run(args: argparse.Namespace) -> int:
    if args.label == BASELINE_NAME:
        msg = f"{BASELINE_NAME!r} names the promoted baseline: give the run another --label"
        raise RunError(msg)
    settings = Settings()
    cases = load_cases(load_questions(datasets.QUESTIONS).questions, datasets.CASES)
    selected = _selected(cases, args.tag, args.limit)
    if not selected:
        msg = "No answer of the dataset has the tags asked for"
        raise DatasetError(msg)
    name = args.model or settings.llm_model
    limits = Limits(
        timeout=settings.llm_timeout_seconds,
        attempts=settings.llm_attempts,
        retry_delay=settings.llm_retry_delay_seconds,
        ceiling=args.case_timeout,
    )
    versions, commit, dirty = store.environment()
    run = RunStore(store.RUNS / args.label)
    run.start(
        RunConfig(
            label=args.label,
            model=name,
            effort=args.effort,
            reps=args.reps,
            timeout=limits.timeout,
            attempts=limits.attempts,
            retry_delay=limits.retry_delay,
            ceiling=limits.ceiling,
            dataset_hash=datasets.dataset_hash(cases),
            prompt_hash=store.prompt_hash(),
            versions=versions,
            git_commit=commit,
            git_dirty=dirty,
            started_at=store.now(),
        )
    )
    grade = partial(
        grade_case,
        model_for=model_for(name),
        limits=limits,
        extra_settings=effort_settings(args.effort),
    )
    pending = pending_pairs(selected, args.reps, run.done())
    failed = asyncio.run(
        run_cases(pending, grade, run, concurrency=args.concurrency, progress=_progress)
    )
    text = summary(run.config(), run.rows(), run.errors())
    (run.directory / _REPORT).write_text(text, encoding="utf-8")
    print(text)
    print(f"The run is in {run.directory}", file=sys.stderr)
    if failed:
        print(
            f"{failed} attempts gave nothing to score. Run the same command again to retry them.",
            file=sys.stderr,
        )
    return 1 if failed else 0


def _report(args: argparse.Namespace) -> int:
    run = RunStore(store.locate(args.run))
    print(summary(run.config(), run.rows(), run.errors()))
    return 0


def _compare(args: argparse.Namespace) -> int:
    a, b = RunStore(store.locate(args.a)), RunStore(store.locate(args.b))
    found = comparison((a.config(), a.rows()), (b.config(), b.rows()))
    print(found.text)
    return 1 if args.fail_on_worse and found.worse else 0


def _promote(args: argparse.Namespace) -> int:
    baseline = RunStore(store.locate(args.run)).promote(store.BASELINE)
    print(f"The run {args.run!r} is now the baseline, in {baseline}")
    return 0


def _render(_args: argparse.Namespace) -> int:
    cases = load_cases(load_questions(datasets.QUESTIONS).questions, datasets.CASES)
    datasets.REVIEW.write_text(render(cases), encoding="utf-8")
    print(f"{len(cases)} answers written to {datasets.REVIEW}")
    return 0


def _snapshot(args: argparse.Namespace) -> int:
    settings = Settings()
    name = args.model or settings.llm_model
    model_for(name)
    requests = increment_requests(load_skill_graph(settings.skill_graph_path), args.increment)
    have = load_questions(datasets.QUESTIONS) if datasets.QUESTIONS.is_file() else QuestionSet()
    generate = make_generator(
        explain_back_agent,
        name,
        timeout=settings.llm_timeout_seconds,
        attempts=settings.llm_attempts,
        retry_delay=settings.llm_retry_delay_seconds,
    )
    try:
        drafted = asyncio.run(
            draft_questions(
                requests,
                args.count,
                generate,
                source=source_of(name, store.now().date()),
                taken=[question.id for question in have.questions],
            )
        )
    except LlmUnavailableError as error:
        print(f"The generator gave nothing: {error}", file=sys.stderr)
        return 1
    grown = QuestionSet(questions=(*have.questions, *drafted))
    datasets.QUESTIONS.write_text(grown.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"{len(drafted)} questions added to {datasets.QUESTIONS}:")
    for question in drafted:
        print(f"- {question.id}: {question.prompt}")
    return 0


def _selected(
    cases: Sequence[GraderCase], tags: Sequence[str], limit: int | None
) -> list[GraderCase]:
    """The cases with any of `tags`, all of them without tags; and of those, `limit` cases
    spread evenly over the dataset's order, so that a small run still crosses its questions.
    """
    tagged = [case for case in cases if not tags or set(tags) & set(case.tags)]
    if limit is None or limit >= len(tagged):
        return tagged
    return [tagged[index * len(tagged) // limit] for index in range(limit)]


def _progress(done: int, total: int, outcome: Row | ErrorRow) -> None:
    if isinstance(outcome, ErrorRow):
        said = f"{outcome.failure}: {outcome.detail}"
    else:
        right = sum(criterion.result == criterion.expected for criterion in outcome.criteria)
        said = (
            f"{outcome.status}, {right}/{len(outcome.criteria)} criteria right,"
            f" {outcome.model_seconds:.1f} s"
        )
    print(f"[{done}/{total}] {outcome.case_id} rep {outcome.rep}: {said}", file=sys.stderr)


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        msg = "must be 1 or more"
        raise argparse.ArgumentTypeError(msg)
    return number


def _increment(text: str) -> tuple[int, int]:
    skill, _, level = text.partition(":")
    if not (skill.isdecimal() and level in {"1", "2", "3", "4"}):
        msg = "must be SKILL:LEVEL, a skill id and a level 1 to 4"
        raise argparse.ArgumentTypeError(msg)
    return int(skill), int(level)
