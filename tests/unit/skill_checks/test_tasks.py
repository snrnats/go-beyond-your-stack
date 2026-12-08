import asyncio
import logging
from datetime import timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st
from procrastinate.jobs import Job

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.skill_checks.tasks import (
    GRADE_SKILL_CHECK,
    RegradeStrategy,
    SkillCheckPendingError,
    _log_stopped_worker,
    regrade_delay,
)

pytestmark = pytest.mark.anyio


def job(attempts: int) -> Job:
    return Job(
        id=1,
        queue="default",
        lock=None,
        queueing_lock=None,
        task_name=GRADE_SKILL_CHECK,
        attempts=attempts,
    )


@pytest.mark.parametrize(
    ("attempts", "seconds"),
    [(0, 30), (1, 60), (2, 120), (5, 960), (6, 1920), (7, 3600), (8, 3600), (10_000, 3600)],
)
def test_the_regrade_delay_doubles_up_to_its_cap_v20(attempts, seconds):
    assert regrade_delay(attempts, base=30, cap=3600, jitter=0) == seconds


def test_jitter_takes_up_to_half_of_the_regrade_delay_off_v20():
    assert regrade_delay(2, base=30, cap=3600, jitter=0.5) == 90
    assert regrade_delay(2, base=30, cap=3600, jitter=1) == 60
    assert regrade_delay(50, base=30, cap=3600, jitter=1) == 1800


@given(
    attempts=st.integers(min_value=0, max_value=10**6),
    jitter=st.floats(min_value=0, max_value=1, exclude_max=True),
)
def test_the_regrade_delay_never_shrinks_with_more_attempts_nor_passes_the_cap_v20(
    attempts, jitter
):
    delay, next_delay = (
        regrade_delay(n, base=30, cap=3600, jitter=jitter) for n in (attempts, attempts + 1)
    )

    assert 15 < delay <= next_delay <= 3600


@pytest.mark.parametrize(
    ("attempts", "shortest", "longest"),
    [(0, 15, 30), (1, 30, 60), (3, 120, 240), (7, 1800, 3600), (500, 1800, 3600)],
)
def test_a_failed_grading_job_is_retried_after_a_growing_capped_wait_v20(
    attempts, shortest, longest
):
    strategy = RegradeStrategy(base=30, cap=3600)
    before = utc_now()

    decision = strategy.get_retry_decision(
        exception=SkillCheckPendingError("pending"), job=job(attempts)
    )

    # Jitter takes up to half of the wait off (`regrade_delay`).
    assert decision.retry_at is not None
    assert before + timedelta(seconds=shortest) < decision.retry_at
    assert decision.retry_at <= utc_now() + timedelta(seconds=longest)


def test_any_failure_of_the_job_is_retried_and_none_is_the_last_v20():
    strategy = RegradeStrategy(base=30, cap=3600)

    for exception in (SkillCheckPendingError("pending"), RuntimeError("a bug"), OSError("no db")):
        assert strategy.get_retry_exception(exception=exception, job=job(10**6)) is not None


def test_a_job_interrupted_by_a_shutdown_runs_again_at_once():
    strategy = RegradeStrategy(base=30, cap=3600)

    decision = strategy.get_retry_decision(exception=asyncio.CancelledError(), job=job(4))

    assert decision.retry_at is not None
    assert decision.retry_at <= utc_now()


async def test_a_worker_that_stops_by_itself_is_logged(caplog):
    async def worker() -> None:
        msg = "the database went away"
        raise ConnectionError(msg)

    crashed = asyncio.ensure_future(worker())
    await asyncio.wait([crashed])

    with caplog.at_level(logging.ERROR):
        _log_stopped_worker(crashed)

    (record,) = caplog.records
    assert record.getMessage() == "The grading worker stopped"
    assert isinstance(record.exc_info[1], ConnectionError)


async def test_a_worker_stopped_with_the_service_is_not_an_error(caplog):
    async def worker() -> None:
        await asyncio.Event().wait()

    stopped = asyncio.ensure_future(worker())
    stopped.cancel()
    await asyncio.wait([stopped])

    with caplog.at_level(logging.ERROR):
        _log_stopped_worker(stopped)

    assert caplog.records == []
