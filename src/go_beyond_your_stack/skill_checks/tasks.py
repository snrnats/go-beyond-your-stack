"""The grading queue: the Procrastinate tasks that grade submitted Skill Checks (V15, V20) and
the worker that runs them. The Procrastinate edge of the slice.
"""

import asyncio
import logging
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import UUID

import procrastinate
from procrastinate import BaseRetryStrategy, RetryDecision
from procrastinate.connector import BaseConnector
from procrastinate.jobs import Job
from pydantic_ai.models import Model
from sqlalchemy import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.commands import grade_skill_check
from go_beyond_your_stack.skill_checks.grader import make_grader
from go_beyond_your_stack.skill_checks.grading import Scoring
from go_beyond_your_stack.skill_checks.llm import outage_model
from go_beyond_your_stack.skill_graph.graph import SkillGraph

logger = logging.getLogger(__name__)

GRADE_SKILL_CHECK = "grade_skill_check"
REQUEUE_STALLED_JOBS = "requeue_stalled_jobs"

# How many jobs the worker runs at a time: a grading job mostly waits for the LLM.
_CONCURRENCY = 4
# How long a stopping worker lets a running job finish before it interrupts it, in seconds.
_SHUTDOWN_GRACE = 10.0
# The longest exponent `regrade_delay` grows by: beyond it every wait is the cap anyway.
_MAX_DOUBLINGS = 32
_random = secrets.SystemRandom()


class SkillCheckPendingError(Exception):
    """A grading job left its Skill Check `pending`: the queue runs the job again later (V20)."""


def regrade_delay(attempts: int, base: float, cap: float, jitter: float) -> float:
    """V20: the seconds a `pending` Skill Check waits for its next grading run, after
    `attempts` runs that failed before the one that just did (0 for the first). Pure.

    The wait starts at `base`, doubles with each attempt and stops growing at `cap`. `jitter`,
    a random number from 0 to 1, takes up to half of it off, so checks that went pending in
    the same outage don't all come back at the same moment. There is no last attempt.
    """
    grown = min(cap, base * 2 ** min(attempts, _MAX_DOUBLINGS))
    return grown * (1 - jitter / 2)


class RegradeStrategy(BaseRetryStrategy):
    """V20: a grading job that failed runs again after `regrade_delay`, a wait that grows up
    to a cap, with jitter; there is no last attempt. A job the worker interrupted to shut down
    didn't fail: it runs again at once.
    """

    def __init__(self, base: float, cap: float) -> None:
        self.base = base
        self.cap = cap

    def get_retry_decision(self, *, exception: BaseException, job: Job) -> RetryDecision:
        if isinstance(exception, asyncio.CancelledError):
            return RetryDecision(retry_at=utc_now())
        seconds = regrade_delay(job.attempts, self.base, self.cap, _random.random())
        return RetryDecision(retry_at=utc_now() + timedelta(seconds=seconds))


def create_queue(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    graph: SkillGraph,
    *,
    model: Model | None = None,
    connector: BaseConnector | None = None,
) -> procrastinate.App:
    """The queue of one running service, with its tasks: `grade_skill_check`, one job per
    submitted Skill Check, and a periodic one that requeues jobs whose worker died.

    Grading follows `settings`. `model` replaces the model they name, and `connector` the
    queue's tables in the service's database: the two seams tests use. A simulated LLM outage
    (V21) replaces any model.
    """
    grader = make_grader(
        outage_model() if settings.simulate_llm_outage else model or settings.llm_model,
        effort=settings.llm_effort,
        timeout=settings.llm_timeout_seconds,
        attempts=settings.llm_attempts,
        retry_delay=settings.llm_retry_delay_seconds,
    )
    scoring = Scoring(settings.kind_weight_mc, settings.kind_weight_eb, settings.pass_mark)
    regrade = RegradeStrategy(settings.regrade_delay_seconds, settings.regrade_delay_cap_seconds)
    queue = procrastinate.App(connector=connector or _database_connector(settings.database_url))

    @queue.task(name=GRADE_SKILL_CHECK, retry=regrade)
    async def grade(check_id: str) -> None:
        status = await grade_skill_check(sessions, graph, grader, scoring, UUID(check_id), utc_now)
        if status == "pending":
            msg = f"Skill check {check_id} is pending: the LLM is unavailable"
            raise SkillCheckPendingError(msg)

    @queue.periodic(cron="* * * * *")
    @queue.task(name=REQUEUE_STALLED_JOBS, queueing_lock=REQUEUE_STALLED_JOBS)
    async def requeue_stalled_jobs(timestamp: int) -> None:  # noqa: ARG001
        """A job whose worker was killed mid-run stays `doing` for ever: queue it again."""
        for job in await queue.job_manager.get_stalled_jobs():
            logger.warning("Requeueing the stalled job %s", job.call_string)
            await queue.job_manager.retry_job(job)

    return queue


async def queue_grading(queue: procrastinate.App, session: AsyncSession, check_id: UUID) -> None:
    """Queue the grading job of a Skill Check on the session's own connection, so the job
    commits or rolls back with the transaction that asked for it (architecture decisions,
    "Settled while building").
    """
    connection = await (await session.connection()).get_raw_connection()
    grading = queue.tasks[GRADE_SKILL_CHECK].configure(connection=connection.driver_connection)
    await grading.defer_async(check_id=str(check_id))


def _database_connector(database_url: str) -> BaseConnector:
    """A connector to the service's database, with a small pool of its own: the queue's tables
    live beside the service's.
    """
    conninfo = make_url(database_url).set(drivername="postgresql")
    return procrastinate.PsycopgConnector(
        conninfo=conninfo.render_as_string(hide_password=False), min_size=1, max_size=4
    )


@asynccontextmanager
async def running_queue(
    queue: procrastinate.App, *, worker: bool, shutdown_grace: float = _SHUTDOWN_GRACE
) -> AsyncGenerator[None]:
    """Keep `queue` open, and with `worker` set its worker running in this process, for as
    long as the block runs. Off, queued jobs wait until something runs them.

    A worker that stops lets a running job finish for `shutdown_grace` seconds, then
    interrupts it; `RegradeStrategy` queues an interrupted job again at once.
    """
    async with queue.open_async():
        if not worker:
            yield
            return
        running = asyncio.create_task(
            queue.run_worker_async(
                concurrency=_CONCURRENCY,
                install_signal_handlers=False,
                shutdown_graceful_timeout=shutdown_grace,
                delete_jobs="successful",
            )
        )
        running.add_done_callback(_log_stopped_worker)
        try:
            yield
        finally:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)


def _log_stopped_worker(worker: asyncio.Task[None]) -> None:
    """A worker that stops before the service does leaves submitted checks ungraded: say so."""
    if not worker.cancelled():
        logger.error("The grading worker stopped", exc_info=worker.exception())
