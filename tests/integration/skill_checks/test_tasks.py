"""The grading queue on Procrastinate's in-memory connector: the tasks run in this process."""

import asyncio
import functools
from uuid import uuid4

import anyio
import pytest
from procrastinate.testing import InMemoryConnector
from pydantic_ai.messages import ModelResponse
from pydantic_ai.models.function import FunctionModel

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.tasks import (
    GRADE_SKILL_CHECK,
    REQUEUE_STALLED_JOBS,
    create_queue,
    queue_grading,
    running_queue,
)
from tests.grader_models import all_met, judging, met, provider_down, scripted
from tests.integration.skill_checks.helpers import (
    EXPLAINED,
    check_row,
    fill_bank,
    new_goal,
    start,
    submit,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def settings(database_url) -> Settings:
    """No waiting between the retries of a call the LLM didn't answer (V18)."""
    return Settings(database_url=database_url, llm_retry_delay_seconds=0, llm_attempts=2)


async def submitted(sessions, graph, user_id, skill, queue):
    await fill_bank(sessions, skill)
    await new_goal(sessions, graph, user_id)
    check = await start(sessions, graph, user_id, skill)
    on_the_queue = functools.partial(queue_grading, queue)
    return await submit(sessions, user_id, check, queue_grading=on_the_queue)


async def run_due_jobs(queue) -> None:
    await queue.run_worker_async(wait=False, install_signal_handlers=False, listen_notify=False)


def grading_jobs(queue) -> list[dict]:
    return [job for job in queue.connector.jobs.values() if job["task_name"] == GRADE_SKILL_CHECK]


async def test_the_grading_job_of_a_submit_grades_the_check(
    sessions, settings, skill_graph, user_id, skill
):
    queue = create_queue(
        settings, sessions, skill_graph, model=all_met(), connector=InMemoryConnector()
    )
    async with queue.open_async():
        check = await submitted(sessions, skill_graph, user_id, skill, queue)

        await run_due_jobs(queue)

    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("graded", 1.0, "pass")
    assert [job["status"] for job in grading_jobs(queue)] == ["succeeded"]


async def test_a_job_that_leaves_its_check_pending_is_retried_later_until_it_succeeds_v20(
    sessions, settings, skill_graph, user_id, skill
):
    all_three = [met(criterion, EXPLAINED) for criterion in ("K1", "K2", "K3")]
    model, calls = scripted(*[provider_down()] * 4, all_three)
    queue = create_queue(
        settings, sessions, skill_graph, model=model, connector=InMemoryConnector()
    )
    async with queue.open_async():
        check = await submitted(sessions, skill_graph, user_id, skill, queue)
        (job,) = grading_jobs(queue)
        runs = []
        for _ in range(2):
            before = utc_now()
            await run_due_jobs(queue)
            runs.append((job["status"], job["attempts"], job["scheduled_at"] > before, len(calls)))
            # Nothing is due until the wait is over.
            await run_due_jobs(queue)
            assert len(calls) == runs[-1][3]
            job.update(scheduled_at=None)
        pending = (await check_row(sessions, check.id)).status

        # The LLM is back.
        await run_due_jobs(queue)

    # Each run asked for the first answer `llm_attempts` times, and then gave up on the rest.
    assert runs == [("todo", 1, True, 2), ("todo", 2, True, 4)]
    assert pending == "pending"
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.verdict, saved.pending_fallback) == ("graded", "pass", True)
    assert job["status"] == "succeeded"


async def test_the_simulated_outage_replaces_any_model_v21(
    sessions, settings, skill_graph, user_id, skill
):
    model, calls = scripted([])
    outage = settings.model_copy(update={"simulate_llm_outage": True})
    queue = create_queue(outage, sessions, skill_graph, model=model, connector=InMemoryConnector())
    async with queue.open_async():
        check = await submitted(sessions, skill_graph, user_id, skill, queue)

        await run_due_jobs(queue)

    assert calls == []
    assert (await check_row(sessions, check.id)).status == "pending"
    assert [(job["status"], job["attempts"]) for job in grading_jobs(queue)] == [("todo", 1)]


async def test_a_job_for_a_check_that_is_gone_succeeds_without_doing_anything(
    sessions, settings, skill_graph
):
    model, calls = scripted([])
    queue = create_queue(
        settings, sessions, skill_graph, model=model, connector=InMemoryConnector()
    )
    async with queue.open_async():
        await queue.tasks[GRADE_SKILL_CHECK].defer_async(check_id=str(uuid4()))

        await run_due_jobs(queue)

    assert [job["status"] for job in grading_jobs(queue)] == ["succeeded"]
    assert calls == []


async def test_a_job_whose_worker_died_is_queued_again(sessions, settings, skill_graph):
    queue = create_queue(
        settings, sessions, skill_graph, model=all_met(), connector=InMemoryConnector()
    )
    async with queue.open_async():
        await queue.tasks[GRADE_SKILL_CHECK].defer_async(check_id=str(uuid4()))
        (job,) = grading_jobs(queue)
        # As a worker that is gone left it: started, and never finished.
        job.update(status="doing", worker_id=999)

        await queue.tasks[REQUEUE_STALLED_JOBS](timestamp=0)

        assert (job["status"], job["attempts"]) == ("todo", 1)
        await run_due_jobs(queue)
    assert job["status"] == "succeeded"


async def test_the_worker_in_the_service_grades_what_is_submitted_and_stops_with_it(
    sessions, settings, skill_graph, user_id, skill
):
    asked = asyncio.Event()

    def judge(criterion: str, answer: str) -> dict:
        asked.set()
        return met(criterion, answer)

    model = judging(judge)
    queue = create_queue(
        settings, sessions, skill_graph, model=model, connector=InMemoryConnector()
    )

    async with running_queue(queue, worker=True):
        check = await submitted(sessions, skill_graph, user_id, skill, queue)
        with anyio.fail_after(10):
            await asked.wait()
    # Leaving the block stopped the worker, which let the job it was running finish first.

    assert (await check_row(sessions, check.id)).status == "graded"
    assert grading_jobs(queue) == []


async def test_a_job_interrupted_by_a_stopping_worker_is_queued_again_at_once(
    sessions, settings, skill_graph, user_id, skill
):
    started = asyncio.Event()

    async def never_answers(_messages, _info) -> ModelResponse:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    connector = InMemoryConnector()
    queue = create_queue(
        settings, sessions, skill_graph, model=FunctionModel(never_answers), connector=connector
    )

    # The service stops while the LLM is still thinking, and doesn't wait for it.
    async with running_queue(queue, worker=True, shutdown_grace=0):
        check = await submitted(sessions, skill_graph, user_id, skill, queue)
        with anyio.fail_after(10):
            await started.wait()
        before = utc_now()

    (job,) = grading_jobs(queue)
    # Not aborted or failed: due again, with nothing written by the run that was cut short.
    assert (job["status"], job["attempts"]) == ("todo", 1)
    assert before <= job["scheduled_at"] <= utc_now()
    assert (await check_row(sessions, check.id)).status == "grading"

    # The next service to start finds the job and grades the check.
    restarted = create_queue(settings, sessions, skill_graph, model=all_met(), connector=connector)
    async with restarted.open_async():
        await run_due_jobs(restarted)
    assert (await check_row(sessions, check.id)).status == "graded"
    assert job["status"] == "succeeded"


async def test_without_a_worker_a_submitted_check_waits_in_the_queue(
    sessions, settings, skill_graph, user_id, skill
):
    connector = InMemoryConnector()
    queue = create_queue(settings, sessions, skill_graph, model=all_met(), connector=connector)

    async with running_queue(queue, worker=False):
        check = await submitted(sessions, skill_graph, user_id, skill, queue)

    assert (await check_row(sessions, check.id)).status == "grading"
    assert [job["status"] for job in grading_jobs(queue)] == ["todo"]
    assert connector.workers == {}
