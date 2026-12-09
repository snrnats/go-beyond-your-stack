"""`fill-question-bank`: the operator's command that fills the Question Bank for one increment
(V2-V4, api.md §3.4). It only reads its arguments and `Settings`, runs `fill_question_bank`
and prints the report.
"""

import argparse
import asyncio
import json
import logging
import secrets
from collections.abc import Sequence

from pydantic_ai.models import Model
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.observability import configure_observability
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.commands import fill_question_bank
from go_beyond_your_stack.skill_checks.generator import (
    explain_back_agent,
    make_generator,
    make_solver,
    multiple_choice_agent,
)
from go_beyond_your_stack.skill_checks.grader import make_grader
from go_beyond_your_stack.skill_checks.llm import outage_model
from go_beyond_your_stack.skill_checks.question_bank import MAX_QUESTIONS, Counts, FillReport
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skill_graph.loader import load_skill_graph


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    model: Model | None = None,
) -> None:
    """Fill the Question Bank as the arguments say, and print the report as JSON.

    A bad argument ends in a usage error, exit code 2, before any LLM call. From then on the
    run ends in a report whatever the LLM does (AV2). `settings` and `model` are seams for
    tests: `model` replaces the LLM the settings name.
    """
    parser = argparse.ArgumentParser(
        prog="fill-question-bank",
        description="Generate questions for one skill increment with the LLM, validate them"
        " and store the ones that pass. Prints a report as JSON: of each kind, requested ="
        " stored + rejected + errors.",
    )
    parser.add_argument("--skill", type=int, required=True, metavar="ID", help="a skill's id")
    parser.add_argument(
        "--level", type=int, required=True, choices=range(1, 5), metavar="N", help="1 to 4"
    )
    for flag, kind in (("--mc", "multiple-choice"), ("--eb", "explain-back")):
        parser.add_argument(
            flag,
            type=int,
            default=0,
            choices=range(MAX_QUESTIONS + 1),
            metavar="N",
            help=f"{kind} questions to add, 0 to {MAX_QUESTIONS} (default 0)",
        )
    args = parser.parse_args(argv)
    if args.mc + args.eb == 0:
        parser.error("ask for at least one question: --mc N or --eb N")
    settings = settings or Settings()
    graph = load_skill_graph(settings.skill_graph_path)
    if graph.skill(args.skill) is None:
        parser.error(f"argument --skill: {args.skill} is not a skill of the Skill Graph")

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    configure_observability("fill-question-bank", settings.phoenix_collector_endpoint)
    report = asyncio.run(_fill(settings, graph, model, args))
    print(json.dumps(report.model_dump()))  # noqa: T201 - the command's output


async def _fill(
    settings: Settings,
    graph: SkillGraph,
    model: Model | None,
    args: argparse.Namespace,
) -> FillReport:
    """Run `fill_question_bank` for the parsed `args` as `settings` say: on their database,
    and with their LLM for every call, or one that is down when they simulate an outage (V21).
    """
    llm = outage_model() if settings.simulate_llm_outage else model or settings.llm_model
    # V10, V18: the effort and the limits of every LLM call, the same as for grading.
    limits = {
        "effort": settings.llm_effort,
        "timeout": settings.llm_timeout_seconds,
        "attempts": settings.llm_attempts,
        "retry_delay": settings.llm_retry_delay_seconds,
    }
    engine = create_async_engine(settings.database_url)
    try:
        return await fill_question_bank(
            async_sessionmaker(engine, expire_on_commit=False),
            graph,
            generate_multiple_choice=make_generator(multiple_choice_agent, llm, **limits),
            generate_explain_back=make_generator(explain_back_agent, llm, **limits),
            solver=make_solver(llm, **limits),
            grader=make_grader(llm, **limits),
            skill_id=args.skill,
            level=args.level,
            requested=Counts(mc=args.mc, eb=args.eb),
            clock=utc_now,
            rng=secrets.SystemRandom(),
        )
    finally:
        await engine.dispose()
