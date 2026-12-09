"""Growing the question set: explain-back questions drafted by the service's own generator,
kept as it wrote them.

A draft is kept when the code can hold it (V1). It is not put to the grader first (V3): the
questions the grader is scored on must not be the ones it already agreed with.
"""

import re
from collections.abc import Sequence
from datetime import date

from evals.datasets import Question
from go_beyond_your_stack.skill_checks.generator import GenerationRequest, Generator
from go_beyond_your_stack.skill_checks.question_bank import ExplainBackDraft, rubric_of
from go_beyond_your_stack.skill_checks.questions import Rubric
from go_beyond_your_stack.skill_graph.graph import SkillGraph


class UnknownIncrementError(ValueError):
    """An increment to draft questions for names a skill the Skill Graph doesn't hold."""


def increment_requests(
    graph: SkillGraph, increments: Sequence[tuple[int, int]]
) -> list[GenerationRequest]:
    """What the generator is asked for each `(skill id, level)` of `increments`, as a fill of
    an empty bank asks it. Raises `UnknownIncrementError`.
    """
    requests = []
    for skill_id, level in increments:
        skill = graph.skill(skill_id)
        if skill is None:
            msg = f"{skill_id} is not a skill of the Skill Graph"
            raise UnknownIncrementError(msg)
        requests.append(
            GenerationRequest(
                skill=skill.name,
                level=level,
                level_name=graph.level(level).name,
                level_description=graph.level(level).description,
                topics=graph.topics_for(skill_id, level),
            )
        )
    return requests


async def draft_questions(
    requests: Sequence[GenerationRequest],
    count: int,
    generate: Generator[ExplainBackDraft],
    *,
    source: str,
    taken: Sequence[str] = (),
) -> list[Question]:
    """Up to `count` questions for each of `requests`, with ids that none of `taken` has. One
    call to the generator per request, one after another. Raises `LlmUnavailableError` from
    the generator.
    """
    used = set(taken)
    questions: list[Question] = []
    for request in requests:
        for draft in (await generate(request, count))[:count]:
            rubric = rubric_of(draft)
            if not isinstance(rubric, Rubric):
                continue
            question = Question(
                id=_free_id(request, used),
                skill=request.skill,
                level=request.level,
                level_name=request.level_name,
                has_topics=bool(request.topics),
                source=source,
                prompt=draft.prompt,
                rubric=rubric,
                strong_answer=draft.strong_answer,
                weak_answer=draft.weak_answer,
            )
            used.add(question.id)
            questions.append(question)
    return questions


def source_of(model: str, day: date) -> str:
    return f"{model} on {day.isoformat()}"


def _free_id(request: GenerationRequest, used: set[str]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", request.skill.lower()).strip("-")
    number = 1
    while (found := f"{slug}-l{request.level}-q{number}") in used:
        number += 1
    return found
