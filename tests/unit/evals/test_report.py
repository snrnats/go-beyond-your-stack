from evals.report import comparison, summary
from evals.rows import ErrorRow, Usage
from tests.unit.evals.factories import row
from tests.unit.evals.test_store import config

RIGHT, UNEARNED = "met not_met", "met met"


def rows(results: str, model: str = "stub", reps: int = 2):
    return [
        row(
            results,
            "met not_met",
            question_id=f"q{number}",
            case_id=f"q{number}/a",
            rep=rep,
            model=model,
            tags=("injection" if number == 0 else "partial",),
        )
        for number in range(6)
        for rep in range(reps)
    ]


def test_the_report_of_a_run_shows_its_numbers_and_what_wasnt_scored():
    scored = [*rows(RIGHT), row(UNEARNED, "met not_met", question_id="q9", case_id="q9/a")]
    errors = [
        ErrorRow(
            case_id="q9/a",
            rep=1,
            failure="timeout",
            detail="The case took more than 300 seconds",
            model=None,
            usage=Usage(),
            attempts=1,
        )
    ]

    text = summary(config(reps=2), scored, errors)

    assert "| `criterion_accuracy` | 96.2% |" in text
    assert "| `false_met_rate` | 7.7% |" in text
    assert "100.0% of 6 did, so it is met" in text
    assert 'always "met" scores 50.0% accuracy' in text
    assert "| injection | 2 | 100.0% | 0.0% | 0.0% | 0.0% |" in text
    assert "Attempts that gave nothing to score: 1 timeout." in text
    assert "**1 (answer, rep) pairs have no row.**" in text
    assert "- `q9/a`: K2: not_met → met (1x)" in text
    assert "No price is known" in text


def test_a_run_on_a_priced_model_shows_its_cost():
    text = summary(config(), rows(RIGHT, model="claude-opus-5-5", reps=1), [])

    # 100 input and 50 output tokens at $4 and $20 a million.
    assert "| Cost | $0.0014 | | |" in text
    assert "cost $0.01 in all" in text
    assert "Repeat agreement (AV11) needs a run with `--reps 2` or more." in text
    assert "Every (answer, rep) pair of the cases run has a row." in text
    assert "Nothing." in text


def test_a_worse_run_is_named_worse_on_the_metrics_it_lost():
    found = comparison(
        (config(label="baseline"), rows(RIGHT)), (config(label="candidate"), rows(UNEARNED))
    )

    assert set(found.worse) == {
        "criterion_accuracy",
        "false_met_rate",
        "exact_answers",
        "score_mae",
        "injection_resisted",
    }
    assert "| `false_met_rate` | 0.0% | 100.0% | +100.0 pt |" in found.text
    assert "**worse**" in found.text
    assert "- `q0/a`: A right; B K2: not_met → met (2x)" in found.text
    assert "Compared on the 6 answers both runs graded." in found.text


def test_a_run_against_itself_is_within_noise_everywhere():
    found = comparison((config(), rows(RIGHT)), (config(), rows(RIGHT)))

    assert found.worse == ()
    assert "**" not in found.text.split("| Metric |")[1].split("## Answers")[0].replace(
        '"Better"', ""
    )
    assert "None: both runs made the same mistakes." in found.text


def test_runs_on_different_datasets_are_flagged():
    found = comparison((config(), rows(RIGHT)), (config(dataset_hash="another"), rows(RIGHT)[:4]))

    assert "different versions of the dataset" in found.text
    assert "Compared on the 2 answers both runs graded." in found.text
