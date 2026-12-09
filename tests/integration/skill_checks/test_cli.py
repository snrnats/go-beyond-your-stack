"""`fill-question-bank` from its arguments to its report, on the test database, with a scripted
model for every LLM call.
"""

import json
from collections import Counter

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.cli import main
from go_beyond_your_stack.skill_checks.models import QuestionRow
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, Rubric
from tests.api.helpers import make_settings
from tests.generator_models import filling, right_option
from tests.question_bank import explain_back_draft, multiple_choice_draft


@pytest.fixture
def settings(tmp_path, graph_data, database_url) -> Settings:
    """Settings on the test database and a graph of this test's own skills."""
    path = tmp_path / "skill-graph.json"
    path.write_text(json.dumps(graph_data), encoding="utf-8")
    return make_settings(database_url, skill_graph_path=path)


@pytest.fixture
def banked(database_url):
    """Reads the bank's questions for a skill: the MC ones, then the EB ones, by prompt."""
    engine = create_engine(database_url, poolclass=NullPool)

    def read(skill: int) -> list[QuestionRow]:
        with Session(engine) as session:
            rows = session.scalars(
                select(QuestionRow)
                .where(QuestionRow.skill_id == skill)
                .order_by(QuestionRow.kind.desc(), QuestionRow.prompt)
            )
            return list(rows)

    yield read
    engine.dispose()


def arguments(skill: int, level: int = 1, **counts: int) -> list[str]:
    flags = [f"--{kind}={count}" for kind, count in counts.items()]
    return ["--skill", str(skill), "--level", str(level), *flags]


def test_the_command_fills_the_bank_and_prints_the_report_v2_v3_v4(settings, skill, banked, capsys):
    two_correct = multiple_choice_draft("MC with two keys")
    two_correct["options"][1] = two_correct["options"][0]
    model, calls = filling(
        mc=[multiple_choice_draft("MC 1"), two_correct, multiple_choice_draft("MC 2", correct=3)],
        eb=[explain_back_draft("EB 1"), explain_back_draft("EB 2", points=(1, 1, 1, 1, 1))],
    )

    main(arguments(skill, level=2, mc=4, eb=2), settings=settings, model=model)

    # The report, alone on stdout: the generator wrote 3 of the 4 MC questions asked for.
    assert capsys.readouterr().out == (
        '{"requested": {"mc": 4, "eb": 2}, "stored": {"mc": 2, "eb": 2},'
        ' "rejected": {"mc": 1, "eb": 0}, "errors": {"mc": 1, "eb": 0}}\n'
    )
    rows = banked(skill)
    assert [(row.kind, row.level, row.prompt) for row in rows] == [
        ("mc", 2, "MC 1"),
        ("mc", 2, "MC 2"),
        ("eb", 2, "EB 1"),
        ("eb", 2, "EB 2"),
    ]
    # AV1: every stored question is one the content types of V1 hold.
    assert all(MultipleChoice.model_validate(row.content) for row in rows[:2])
    assert [len(Rubric.model_validate(row.content).criteria) for row in rows[2:]] == [3, 5]
    # One call per kind drafts, one solves each well-formed MC draft, two grade each EB one.
    assert Counter(calls) == {"mc": 1, "eb": 1, "solver": 2, "grader": 4}


def test_a_question_that_fails_its_validation_is_rejected_not_stored_v3(
    settings, skill, banked, capsys
):
    model, _ = filling(
        mc=[multiple_choice_draft("MC 1"), multiple_choice_draft("MC 2")],
        eb=[explain_back_draft("EB 1")],
        # The solver never finds the key, and the grader finds the weak answer as good.
        solve=lambda request: (right_option(request) + 1) % 4,
        judge=lambda criterion, answer: {"id": criterion, "met": True, "evidence": answer},
    )

    main(arguments(skill, mc=2, eb=1), settings=settings, model=model)

    assert json.loads(capsys.readouterr().out) == {
        "requested": {"mc": 2, "eb": 1},
        "stored": {"mc": 0, "eb": 0},
        "rejected": {"mc": 2, "eb": 1},
        "errors": {"mc": 0, "eb": 0},
    }
    assert banked(skill) == []


def test_with_a_simulated_outage_the_command_still_ends_in_a_report_av2_v21(
    settings, skill, banked, capsys, monkeypatch
):
    # As an operator runs it: everything from the environment, and no seam.
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.setenv("SKILL_GRAPH_PATH", str(settings.skill_graph_path))
    monkeypatch.setenv("SIMULATE_LLM_OUTAGE", "true")
    monkeypatch.setenv("LLM_RETRY_DELAY_SECONDS", "0")

    main(arguments(skill, mc=2, eb=3))

    assert json.loads(capsys.readouterr().out) == {
        "requested": {"mc": 2, "eb": 3},
        "stored": {"mc": 0, "eb": 0},
        "rejected": {"mc": 0, "eb": 0},
        "errors": {"mc": 2, "eb": 3},
    }
    assert banked(skill) == []


def test_a_simulated_outage_replaces_any_model_v21(settings, skill, capsys):
    outage = settings.model_copy(update={"simulate_llm_outage": True})
    model, calls = filling(mc=[multiple_choice_draft()])

    main(arguments(skill, mc=1), settings=outage, model=model)

    assert json.loads(capsys.readouterr().out)["errors"] == {"mc": 1, "eb": 0}
    assert calls == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        pytest.param(["--level=1", "--mc=1"], "--skill", id="no skill"),
        pytest.param(["--skill={skill}", "--mc=1"], "--level", id="no level"),
        pytest.param(["--skill=sql", "--level=1", "--mc=1"], "--skill", id="a skill's name"),
        pytest.param(["--skill={unknown}", "--level=1", "--mc=1"], "--skill", id="unknown skill"),
        pytest.param(["--skill={skill}", "--level=0", "--mc=1"], "--level", id="level 0"),
        pytest.param(["--skill={skill}", "--level=5", "--mc=1"], "--level", id="level 5"),
        pytest.param(["--skill={skill}", "--level=1", "--mc=21"], "--mc", id="21 mc"),
        pytest.param(["--skill={skill}", "--level=1", "--eb=-1"], "--eb", id="-1 eb"),
        pytest.param(["--skill={skill}", "--level=1", "--eb=21"], "--eb", id="21 eb"),
        pytest.param(["--skill={skill}", "--level=1"], "at least one question", id="no question"),
        pytest.param(
            ["--skill={skill}", "--level=1", "--mc=0", "--eb=0"],
            "at least one question",
            id="0 questions",
        ),
    ],
)
def test_a_bad_argument_is_a_usage_error_before_any_llm_call(
    settings, skill, capsys, argv, message
):
    model, calls = filling(mc=[multiple_choice_draft()], eb=[explain_back_draft()])
    # The graph has `skill` and the skill after it (`check_graph_data`), and no other.
    argv = [argument.format(skill=skill, unknown=skill + 2) for argument in argv]

    with pytest.raises(SystemExit) as exit_:
        main(argv, settings=settings, model=model)

    assert exit_.value.code == 2
    output = capsys.readouterr()
    assert output.out == ""
    assert message in output.err
    assert calls == []
