from datetime import date

import pytest

from evals.snapshot import UnknownIncrementError, draft_questions, increment_requests, source_of
from go_beyond_your_stack.skill_checks.generator import GenerationRequest
from go_beyond_your_stack.skill_checks.question_bank import ExplainBackDraft
from tests.question_bank import explain_back_draft

pytestmark = pytest.mark.anyio


def draft(prompt: str, points: tuple[int, ...]) -> ExplainBackDraft:
    return ExplainBackDraft.model_validate(explain_back_draft(prompt, points))


def test_an_increment_is_asked_for_as_a_fill_of_an_empty_bank_asks(skill_graph):
    with_topics, without = increment_requests(skill_graph, [(2, 1), (3, 2)])

    assert (with_topics.skill, with_topics.level, with_topics.level_name) == (
        "TypeScript",
        1,
        "Basic",
    )
    assert with_topics.level_description == "Knows the basics."
    assert len(with_topics.topics) == 2
    assert without.topics == ()
    assert with_topics.banked_prompts == ()
    with pytest.raises(UnknownIncrementError):
        increment_requests(skill_graph, [(999, 1)])


async def test_drafts_the_bank_could_hold_become_questions_with_free_ids(skill_graph):
    asked = []

    async def generate(request: GenerationRequest, count: int):
        asked.append((request.skill, count))
        return [
            draft(f"Explain {request.skill} idea {number}?", (2, 1, 1)) for number in range(count)
        ]

    questions = await draft_questions(
        increment_requests(skill_graph, [(2, 1), (3, 2)]),
        2,
        generate,
        source=source_of("anthropic:claude-opus-5-5", date(2026, 12, 9)),
        taken=["typescript-l1-q1"],
    )

    assert asked == [("TypeScript", 2), ("Node.js", 2)]
    assert [question.id for question in questions] == [
        "typescript-l1-q2",
        "typescript-l1-q3",
        "node-js-l2-q1",
        "node-js-l2-q2",
    ]
    first = questions[0]
    assert first.has_topics
    assert first.source == "anthropic:claude-opus-5-5 on 2026-12-09"
    assert [criterion.id for criterion in first.rubric.criteria] == ["K1", "K2", "K3"]
    assert first.strong_answer
    assert not questions[2].has_topics


async def test_a_draft_the_bank_couldnt_hold_is_left_out(skill_graph):
    async def generate(_request: GenerationRequest, _count: int):
        return [
            draft("Too few criteria?", (1, 1)),
            draft("Fine?", (1, 1, 1)),
        ]

    questions = await draft_questions(
        increment_requests(skill_graph, [(2, 1)]), 2, generate, source="a test"
    )

    assert [question.prompt for question in questions] == ["Fine?"]
