"""Where a run is kept: `runs/grader/<label>/` holds `run.json` (what was run),
`results.jsonl` (a row per graded answer, written as each is graded), `errors.jsonl` (the
attempts that gave nothing to score) and `traces/`.

A run that stopped is resumed by running it again: the rows it has are kept, and only the
(case, rep) pairs without one are graded. The promoted baseline, in `baselines/grader/`, is
the run later ones are compared against, and the only one in the repository.
"""

import hashlib
import json
import shutil
import subprocess
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from evals.rows import ErrorRow, Row
from go_beyond_your_stack.skill_checks.grader import INSTRUCTIONS, Judgements, grading_prompt
from go_beyond_your_stack.skill_checks.questions import Rubric

_ROOT = Path(__file__).parent
RUNS = _ROOT / "runs" / "grader"
BASELINE = _ROOT / "baselines" / "grader"
BASELINE_NAME = "baseline"

_CONFIG = "run.json"
_RESULTS = "results.jsonl"
_ERRORS = "errors.jsonl"
_TRACES = "traces"


class RunError(ValueError):
    """A run can't be found, or can't be continued as asked."""


class RunConfig(BaseModel):
    """What a run measured, and on what."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: str
    model: str
    # The effort level asked of the model; None, in runs made before it was always set, left
    # it at the model's own default.
    effort: str | None
    reps: int
    timeout: float
    attempts: int
    retry_delay: float
    ceiling: float
    dataset_hash: str
    prompt_hash: str
    versions: dict[str, str]
    git_commit: str
    git_dirty: bool
    started_at: datetime

    def same_experiment(self, other: "RunConfig") -> bool:
        """Whether two runs asked the same model the same things in the same way, so that
        their rows may share a file.
        """
        mine = self.model_dump(exclude=_NOT_THE_EXPERIMENT)
        return mine == other.model_dump(exclude=_NOT_THE_EXPERIMENT)


# What may differ between two sittings of one run: more reps, and when and from which commit.
# A change to the prompt, the model or the cases shows in the fields that are left.
_NOT_THE_EXPERIMENT = {"reps", "started_at", "git_commit", "git_dirty", "versions"}


def prompt_hash() -> str:
    """What identifies the request the grader sends: its instructions, the schema of its
    output, and the wording of the request around a question and an answer.
    """
    rubric = Rubric.model_validate(
        {"criteria": [{"id": f"K{n}", "text": f"idea {n}", "points": 1} for n in (1, 2, 3)]}
    )
    sent = [
        INSTRUCTIONS,
        json.dumps(Judgements.model_json_schema(), sort_keys=True),
        grading_prompt("question", rubric, "answer"),
    ]
    return hashlib.sha256("\n".join(sent).encode()).hexdigest()[:16]


def environment() -> tuple[dict[str, str], str, bool]:
    """The versions of the libraries that shape a request, the commit, and whether the
    working tree differs from it.
    """
    versions = {name: version(name) for name in ("pydantic-ai-slim", "anthropic")}

    def git(*arguments: str) -> str:
        done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            ["git", *arguments],  # noqa: S607 - git from the PATH, as everywhere in this repo
            cwd=_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout.strip()

    return versions, git("rev-parse", "--short", "HEAD") or "unknown", bool(git("status", "-s"))


def now() -> datetime:
    return datetime.now(UTC)


def locate(name: str) -> Path:
    """The directory of the run `name`: a label under `runs/`, or `baseline`."""
    directory = BASELINE if name == BASELINE_NAME else RUNS / name
    if not (directory / _CONFIG).is_file():
        msg = f"There is no run {name!r} ({directory})"
        raise RunError(msg)
    return directory


class RunStore:
    """The files of one run."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def start(self, config: RunConfig) -> None:
        """Start the run, or continue it when `config` is the same experiment as the one it
        holds. Raises `RunError` when it holds another: its rows couldn't be told apart.
        """
        if (self.directory / _CONFIG).is_file():
            held = self.config()
            if not held.same_experiment(config):
                msg = (
                    f"The run {config.label!r} was made with another model, effort, prompt,"
                    " dataset or limits. Give this one another --label."
                )
                raise RunError(msg)
            config = config.model_copy(update={"reps": max(config.reps, held.reps)})
        (self.directory / _TRACES).mkdir(parents=True, exist_ok=True)
        (self.directory / _CONFIG).write_text(config.model_dump_json(indent=2) + "\n")

    def config(self) -> RunConfig:
        return RunConfig.model_validate_json((self.directory / _CONFIG).read_text())

    def rows(self) -> list[Row]:
        return [Row.model_validate_json(line) for line in self._lines(_RESULTS)]

    def errors(self) -> list[ErrorRow]:
        return [ErrorRow.model_validate_json(line) for line in self._lines(_ERRORS)]

    def done(self) -> set[tuple[str, int]]:
        """The (case, rep) pairs that have a row. An error never counts: its pair is graded
        again when the run is resumed.
        """
        return {(row.case_id, row.rep) for row in self.rows()}

    def add(self, outcome: Row | ErrorRow, trace: list[dict[str, object]]) -> None:
        """Keep what grading one case gave, at once: a run that stops loses nothing."""
        name = _RESULTS if isinstance(outcome, Row) else _ERRORS
        with (self.directory / name).open("a", encoding="utf-8") as file:
            file.write(outcome.model_dump_json() + "\n")
        slug = outcome.case_id.replace("/", "__")
        trace_file = self.directory / _TRACES / f"{slug}_rep{outcome.rep}.json"
        trace_file.write_text(json.dumps(trace, indent=2, ensure_ascii=False) + "\n")

    def promote(self, baseline: Path = BASELINE) -> Path:
        """Make this run the baseline: its rows and what it ran on. The traces stay behind."""
        baseline.mkdir(parents=True, exist_ok=True)
        for name in (_CONFIG, _RESULTS):
            shutil.copyfile(self.directory / name, baseline / name)
        return baseline

    def _lines(self, name: str) -> list[str]:
        file = self.directory / name
        if not file.is_file():
            return []
        return [line for line in file.read_text(encoding="utf-8").splitlines() if line.strip()]
