"""Running the cases of a run: several at a time, each kept as soon as it is graded."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence

from evals.datasets import GraderCase
from evals.grader_suite import Graded
from evals.rows import ErrorRow, Row, Usage
from evals.store import RunStore

logger = logging.getLogger(__name__)

# Grades one case for one rep.
type GradeCase = Callable[[GraderCase, int], Awaitable[Graded]]
# Told of each case as it is kept: how many are done, of how many, and what came of this one.
type Progress = Callable[[int, int, Row | ErrorRow], None]


def pending_pairs(
    cases: Sequence[GraderCase], reps: int, done: set[tuple[str, int]]
) -> list[tuple[GraderCase, int]]:
    """The (case, rep) pairs of a run that have no row yet: a first rep of every case before
    a second of any.
    """
    return [(case, rep) for rep in range(reps) for case in cases if (case.id, rep) not in done]


async def run_cases(
    pending: Sequence[tuple[GraderCase, int]],
    grade: GradeCase,
    store: RunStore,
    *,
    concurrency: int,
    progress: Progress | None = None,
) -> int:
    """Grade every (case, rep) of `pending`, `concurrency` at a time, and keep each as it
    comes. Returns how many gave nothing to score: those are graded again when the run is
    resumed.
    """
    slots = asyncio.Semaphore(concurrency)
    finished = 0
    failed = 0

    async def one(case: GraderCase, rep: int) -> None:
        nonlocal finished, failed
        async with slots:
            try:
                graded = await grade(case, rep)
            except Exception as error:
                # A fault of the harness is the error of its own case, never a wrong grading,
                # and never the end of a run that the other cases were paid for.
                logger.exception("Grading the case %s failed", case.id)
                graded = Graded(
                    ErrorRow(
                        case_id=case.id,
                        rep=rep,
                        failure="harness_error",
                        detail=f"{type(error).__name__}: {error}",
                        model=None,
                        usage=Usage(),
                        attempts=0,
                    ),
                    [],
                )
        store.add(graded.outcome, graded.trace)
        finished += 1
        failed += isinstance(graded.outcome, ErrorRow)
        if progress is not None:
            progress(finished, len(pending), graded.outcome)

    await asyncio.gather(*(one(case, rep) for case, rep in pending))
    return failed
