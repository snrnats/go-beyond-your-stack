"""Small factories for the skill check tests of every layer: Question Bank questions, the
drafts a generator writes of them, and a Skill Graph file whose skills no other test has."""

from collections.abc import Sequence
from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

from go_beyond_your_stack.skill_checks.models import QuestionRow
from tests.skill_graph_levels import LEVELS

CREATED_AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
# The text of the correct option of a `multiple_choice_draft`, wherever a shuffle puts it.
RIGHT = "The right option"
# The reference answers of an `explain_back_draft`, both long enough to grade (V12).
STRONG = "A strong answer states every idea."
WEAK = "A weak answer misses the point."


def check_graph_data() -> dict:
    """A Skill Graph file with two skills of this call's own, the first in `nodes` the lower.

    The Question Bank is shared by every user and every test of an xdist worker, so a test
    that fills it uses skills of its own and never sees another test's questions. "check-goal"
    targets the first skill at level 2 and the second at level 1.
    """
    skill = 1000 + uuid4().int % 2**30
    other = skill + 1
    return {
        "version": "check-1",
        "levels": deepcopy(LEVELS),
        "nodes": [{"id": skill, "name": "Skill"}, {"id": other, "name": "Other skill"}],
        "goalTemplates": [
            {
                "id": "check-goal",
                "kind": "role",
                "name": "Check goal",
                "target": [{"skill": skill, "level": 2}, {"skill": other, "level": 1}],
            },
        ],
        "topics": [],
    }


def multiple_choice(correct: int = 0) -> dict:
    """The content of an MC question whose option `correct` is the right one."""
    return {
        "options": [
            {
                "text": f"Option {index}",
                "correct": index == correct,
                "misconception": None if index == correct else f"Misconception {index}",
            }
            for index in range(4)
        ]
    }


def rubric(points: Sequence[int] = (2, 1, 1)) -> dict:
    """The content of an EB question: one Criterion per item of `points`."""
    return {
        "criteria": [
            {"id": f"K{number}", "text": f"Criterion {number}", "points": worth}
            for number, worth in enumerate(points, start=1)
        ]
    }


def questions(skill: int, level: int, *, mc: int = 2, eb: int = 3) -> list[QuestionRow]:
    """Unsaved bank questions for an increment: the MC ones, then the EB ones, each kind in
    question id order, which is the order a user who saw none of them is served them in (V6).
    """
    rows = []
    for kind, count, content in (("mc", mc, multiple_choice()), ("eb", eb, rubric())):
        ids = sorted(uuid4() for _ in range(count))
        rows += [
            QuestionRow(
                id=question_id,
                skill_id=skill,
                level=level,
                kind=kind,
                prompt=f"{kind.upper()} question {number}",
                content=content,
                created_at=CREATED_AT,
            )
            for number, question_id in enumerate(ids, start=1)
        ]
    return rows


def multiple_choice_draft(prompt: str = "MC draft", correct: int = 0) -> dict:
    """An MC question as a generator drafts it; its option `correct` is the right one."""
    return {
        "prompt": prompt,
        "options": [
            {
                "text": RIGHT if index == correct else f"Wrong option {index}",
                "correct": index == correct,
                "misconception": None if index == correct else f"Misconception {index}",
            }
            for index in range(4)
        ],
    }


def explain_back_draft(
    prompt: str = "EB draft",
    points: Sequence[int] = (2, 1, 1),
    *,
    strong: str = STRONG,
    weak: str = WEAK,
) -> dict:
    """An EB question as a generator drafts it: one Criterion per item of `points`, without
    ids, and the two reference answers.
    """
    return {
        "prompt": prompt,
        "criteria": [
            {"text": f"Criterion {number}", "points": worth}
            for number, worth in enumerate(points, start=1)
        ],
        "strong_answer": strong,
        "weak_answer": weak,
    }
