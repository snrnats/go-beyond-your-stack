from datetime import UTC, datetime

import pytest

from evals import store
from evals.rows import ErrorRow, Usage
from evals.store import RunConfig, RunError, RunStore, locate, prompt_hash
from tests.unit.evals.factories import row


def config(**changes) -> RunConfig:
    fields = {
        "label": "candidate",
        "model": "stub:oracle",
        "effort": None,
        "reps": 1,
        "timeout": 60,
        "attempts": 3,
        "retry_delay": 1,
        "ceiling": 300,
        "dataset_hash": "d" * 16,
        "prompt_hash": "p" * 16,
        "versions": {"pydantic-ai-slim": "2.79.0"},
        "git_commit": "abc1234",
        "git_dirty": False,
        "started_at": datetime(2026, 12, 9, tzinfo=UTC),
    }
    return RunConfig.model_validate(fields | changes)


def error(case_id: str = "q/a", rep: int = 0) -> ErrorRow:
    return ErrorRow(
        case_id=case_id,
        rep=rep,
        failure="serving_error",
        detail="The provider is down",
        model=None,
        usage=Usage(),
        attempts=3,
    )


@pytest.fixture
def run(tmp_path) -> RunStore:
    started = RunStore(tmp_path / "runs" / "candidate")
    started.start(config())
    return started


def test_a_run_keeps_each_row_and_its_trace_as_it_comes(run):
    run.add(row(case_id="q/a"), [{"messages": []}])
    run.add(row(case_id="q/a", rep=1), [])

    assert [(kept.case_id, kept.rep) for kept in run.rows()] == [("q/a", 0), ("q/a", 1)]
    assert run.done() == {("q/a", 0), ("q/a", 1)}
    assert (run.directory / "traces" / "q__a_rep0.json").read_text().startswith("[")
    assert run.config() == config()


def test_an_error_is_kept_apart_and_its_pair_stays_to_do(run):
    run.add(error("q/b"), [])

    assert run.rows() == []
    assert run.done() == set()
    assert [kept.failure for kept in run.errors()] == ["serving_error"]


def test_a_run_is_resumed_with_what_it_has_and_may_grow_its_reps(run):
    run.add(row(case_id="q/a"), [])

    RunStore(run.directory).start(config(reps=3, git_commit="def5678", git_dirty=True))
    RunStore(run.directory).start(config(reps=2))

    assert run.done() == {("q/a", 0)}
    assert run.config().reps == 3


@pytest.mark.parametrize(
    "change",
    [
        {"model": "anthropic:claude-haiku-5-5"},
        {"effort": "low"},
        {"prompt_hash": "another"},
        {"dataset_hash": "another"},
        {"timeout": 10},
    ],
)
def test_a_label_is_not_reused_for_another_experiment(run, change):
    with pytest.raises(RunError, match="another --label"):
        RunStore(run.directory).start(config(**change))


def test_a_promoted_run_becomes_the_baseline_without_its_traces(run, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(store, "BASELINE", tmp_path / "baseline")
    run.add(row(case_id="q/a"), [{"messages": []}])
    run.add(error("q/b"), [])

    baseline = RunStore(locate("candidate")).promote(store.BASELINE)

    assert sorted(path.name for path in baseline.iterdir()) == ["results.jsonl", "run.json"]
    assert RunStore(locate("baseline")).rows() == run.rows()
    with pytest.raises(RunError, match="no run 'missing'"):
        locate("missing")


def test_the_prompt_hash_changes_with_what_the_grader_is_told(monkeypatch):
    before = prompt_hash()

    monkeypatch.setattr(store, "INSTRUCTIONS", "Grade generously.")

    assert len(before) == 16
    assert prompt_hash() != before


def test_the_environment_names_the_libraries_and_the_commit():
    versions, commit, dirty = store.environment()

    assert set(versions) == {"pydantic-ai-slim", "anthropic"}
    assert commit
    assert isinstance(dirty, bool)
