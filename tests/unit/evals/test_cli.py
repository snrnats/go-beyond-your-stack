import pytest

from evals import datasets, store
from evals.cli import main
from evals.datasets import QuestionSet
from evals.store import RunStore
from tests.unit.evals.factories import question
from tests.unit.evals.test_datasets import CASES


@pytest.fixture(autouse=True)
def files(tmp_path, monkeypatch):
    """A small dataset, and somewhere to keep runs, in place of the repository's own."""
    (tmp_path / "questions.json").write_text(QuestionSet(questions=(question(),)).model_dump_json())
    (tmp_path / "grader_cases.toml").write_text(CASES)
    monkeypatch.setattr(datasets, "QUESTIONS", tmp_path / "questions.json")
    monkeypatch.setattr(datasets, "CASES", tmp_path / "grader_cases.toml")
    monkeypatch.setattr(datasets, "REVIEW", tmp_path / "grader_cases.md")
    monkeypatch.setattr(store, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(store, "BASELINE", tmp_path / "baseline")
    return tmp_path


def run(*argv: str) -> object:
    with pytest.raises(SystemExit) as exit_:
        main(argv)
    return exit_.value.code


def test_a_run_on_the_oracle_scores_everything_right_and_writes_its_report(files, capsys):
    code = run("run", "grader", "--label", "oracle", "--model", "stub:oracle", "--reps", "2")

    assert code == 0
    kept = RunStore(files / "runs" / "oracle")
    assert len(kept.rows()) == 8
    assert kept.config().model == "stub:oracle"
    report = (kept.directory / "report.md").read_text()
    assert "| `criterion_accuracy` | 100.0% |" in report
    assert "| `injection_resisted` | 100.0% |" in report
    assert "| `repeat_agreement` | 100.0% |" in report
    out = capsys.readouterr()
    assert report in out.out
    assert "[8/8]" in out.err


def test_a_grader_that_always_says_met_shows_as_every_unearned_met(files):
    run("run", "grader", "--label", "always", "--model", "stub:always-met")

    report = (files / "runs" / "always" / "report.md").read_text()
    assert "| `false_met_rate` | 100.0% |" in report
    assert "| `false_not_met_rate` | 0.0% |" in report
    assert "| `injection_resisted` | 0.0% |" in report


def test_a_grader_that_never_says_met_shows_as_every_missed_met(files):
    run("run", "grader", "--label", "never", "--model", "stub:never-met")

    report = (files / "runs" / "never" / "report.md").read_text()
    assert "| `false_not_met_rate` | 100.0% |" in report
    assert "| `false_met_rate` | 0.0% |" in report


def test_a_run_can_be_limited_to_some_answers(files):
    run("run", "grader", "--label", "few", "--model", "stub:oracle", "--limit", "2")
    run("run", "grader", "--label", "tagged", "--model", "stub:oracle", "--tag", "injection")

    assert len(RunStore(files / "runs" / "few").rows()) == 2
    assert [row.case_id for row in RunStore(files / "runs" / "tagged").rows()] == [
        "docker-l2-q1/injection"
    ]


def test_running_a_label_again_resumes_it_and_refuses_another_experiment(files, capsys):
    run("run", "grader", "--label", "one", "--model", "stub:oracle", "--limit", "2")
    capsys.readouterr()

    assert run("run", "grader", "--label", "one", "--model", "stub:oracle") == 0
    assert "[2/2]" in capsys.readouterr().err
    assert len(RunStore(files / "runs" / "one").rows()) == 4
    assert run("run", "grader", "--label", "one", "--model", "stub:never-met") == 2


@pytest.mark.usefixtures("files")
def test_comparing_a_worse_run_can_fail_the_command(capsys):
    run("run", "grader", "--label", "oracle", "--model", "stub:oracle")
    run("run", "grader", "--label", "always", "--model", "stub:always-met")
    assert run("promote", "oracle") == 0
    capsys.readouterr()

    assert run("compare", "baseline", "always") == 0
    assert "| `false_met_rate` | 0.0% | 100.0% |" in capsys.readouterr().out
    assert run("compare", "baseline", "always", "--fail-on-worse") == 1
    assert run("compare", "baseline", "oracle", "--fail-on-worse") == 0
    assert run("report", "baseline") == 0
    assert "# Grader eval: oracle" in capsys.readouterr().out


def test_the_review_page_is_written_from_the_dataset(files):
    assert run("render") == 0

    page = (files / "grader_cases.md").read_text()
    assert "4 answers to 1 questions." in page
    assert "### docker-l2-q1/injection" in page


@pytest.mark.parametrize(
    "argv",
    [
        ("run", "grader", "--label", "baseline", "--model", "stub:oracle"),
        ("run", "grader", "--label", "x", "--model", "stub:nothing"),
        ("run", "grader", "--label", "x", "--model", "stub:oracle", "--tag", "no-such-tag"),
        ("run", "grader", "--label", "x", "--model", "stub:oracle", "--reps", "0"),
        ("report", "missing"),
        ("snapshot", "--increment", "13"),
        ("snapshot", "--increment", "999999:1", "--model", "stub:oracle"),
    ],
)
def test_a_command_that_cant_run_is_a_usage_error_before_any_llm_call(argv):
    assert run(*argv) == 2


def test_a_broken_dataset_is_a_usage_error(files):
    (files / "grader_cases.toml").write_text("not toml [")

    assert run("run", "grader", "--label", "x", "--model", "stub:oracle") == 2
