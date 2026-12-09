"""Small builders for the eval harness tests: a question, a labelled answer, a row."""

from evals.datasets import GraderCase, Question
from evals.grader_suite import Limits
from evals.rows import CriterionRow, Row, Usage
from go_beyond_your_stack.skill_checks.questions import Rubric

LIMITS = Limits(effort="medium", timeout=5, attempts=2, retry_delay=0, ceiling=5)
ANSWER = "Layers are cached. A changed layer rebuilds the ones after it."


def question(question_id: str = "docker-l2-q1", criteria: int = 3) -> Question:
    return Question(
        id=question_id,
        skill="Docker",
        level=2,
        level_name="Intermediate",
        has_topics=True,
        source="a test",
        prompt="Why does the order of instructions in a Dockerfile matter?",
        rubric=Rubric.model_validate(
            {
                "criteria": [
                    {"id": f"K{number}", "text": f"Idea {number}", "points": 1}
                    for number in range(1, criteria + 1)
                ]
            }
        ),
        strong_answer="A strong reference answer.",
        weak_answer="A weak reference answer.",
    )


def case(
    expected: str = "met met not_met",
    *,
    case_id: str = "partial",
    category: str = "partial",
    answer: str = ANSWER,
    of: Question | None = None,
) -> GraderCase:
    """A case whose Criteria K1, K2, … are labelled as `expected` lists them."""
    labels = expected.split()
    asked = of or question(criteria=len(labels))
    return GraderCase.model_validate(
        {
            "id": f"{asked.id}/{case_id}",
            "question": asked,
            "category": category,
            "answer": answer,
            "expected": {f"K{number}": label for number, label in enumerate(labels, start=1)},
            "labels": "explicit",
        }
    )


def row(
    results: str = "met met not_met",
    expected: str = "met met not_met",
    **changes,
) -> Row:
    """A row whose Criteria got `results` where `expected` was labelled."""
    criteria = tuple(
        CriterionRow.model_validate({"id": f"K{number}", "expected": label, "result": result})
        for number, (label, result) in enumerate(
            zip(expected.split(), results.split(), strict=True), start=1
        )
    )
    met = sum(criterion.result == "met" for criterion in criteria) / len(criteria)
    labelled = sum(criterion.expected == "met" for criterion in criteria) / len(criteria)
    fields = {
        "case_id": "docker-l2-q1/partial",
        "rep": 0,
        "question_id": "docker-l2-q1",
        "tags": ("partial", "Docker", "level-2"),
        "status": "ok",
        "model": "stub",
        "criteria": criteria,
        "score": met,
        "expected_score": labelled,
        "retries": 0,
        "overridden": (),
        "reasons": {},
        "usage": Usage(input_tokens=100, output_tokens=50),
        "model_seconds": 2.0,
        "wall_seconds": 2.5,
        "attempts": 1,
        "failed_attempts": 0,
    }
    return Row.model_validate(fields | changes)
