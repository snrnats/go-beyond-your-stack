import pytest

from evals.grader_suite import Graded, grade_case
from evals.models import model_for
from evals.runner import pending_pairs, run_cases
from evals.store import RunStore
from tests.unit.evals.factories import LIMITS, case
from tests.unit.evals.test_store import config

pytestmark = pytest.mark.anyio

CASES = [case(case_id="a"), case(case_id="b"), case(case_id="c")]


@pytest.fixture
def run(tmp_path) -> RunStore:
    started = RunStore(tmp_path / "candidate")
    started.start(config())
    return started


async def oracle(graded_case, rep) -> Graded:
    return await grade_case(graded_case, rep, model_for("stub:oracle"), LIMITS)


def test_the_pairs_to_do_are_every_first_rep_then_every_second():
    done = {("docker-l2-q1/b", 0)}

    pending = pending_pairs(CASES, 2, done)

    assert [(pair[0].id.removeprefix("docker-l2-q1/"), pair[1]) for pair in pending] == [
        ("a", 0),
        ("c", 0),
        ("a", 1),
        ("b", 1),
        ("c", 1),
    ]


async def test_every_pair_is_graded_kept_and_reported(run):
    seen = []

    failed = await run_cases(
        pending_pairs(CASES, 2, run.done()),
        oracle,
        run,
        concurrency=2,
        progress=lambda done, total, outcome: seen.append((done, total, outcome.case_id)),
    )

    assert failed == 0
    assert run.done() == {(graded_case.id, rep) for graded_case in CASES for rep in (0, 1)}
    assert [(done, total) for done, total, _ in seen] == [(n, 6) for n in range(1, 7)]


async def test_a_run_that_is_resumed_grades_only_what_is_missing(run):
    graded = []

    async def counting(graded_case, rep) -> Graded:
        graded.append((graded_case.id, rep))
        return await oracle(graded_case, rep)

    await run_cases(pending_pairs(CASES[:2], 1, run.done()), counting, run, concurrency=4)
    await run_cases(pending_pairs(CASES, 1, run.done()), counting, run, concurrency=4)

    assert sorted(graded) == sorted((graded_case.id, 0) for graded_case in CASES)
    assert len(run.rows()) == 3


async def test_a_fault_of_the_harness_is_one_cases_error_and_the_run_goes_on(run):
    async def faulty(graded_case, rep) -> Graded:
        if graded_case.id.endswith("/b"):
            msg = "a bug"
            raise RuntimeError(msg)
        return await oracle(graded_case, rep)

    failed = await run_cases(pending_pairs(CASES, 1, run.done()), faulty, run, concurrency=1)

    assert failed == 1
    assert len(run.rows()) == 2
    assert [(error.case_id, error.failure) for error in run.errors()] == [
        ("docker-l2-q1/b", "harness_error")
    ]
    assert ("docker-l2-q1/b", 0) not in run.done()
