"""The operator's reads of the Question Bank. The bank is shared by every test of a worker, so
a test either narrows its reads to skills of its own or reads a database of its own.
"""

from datetime import datetime

import pytest

from go_beyond_your_stack.skill_checks.models import QuestionRow
from go_beyond_your_stack.skill_checks.queries import count_questions, list_questions
from go_beyond_your_stack.skill_checks.schemas import (
    BankedExplainBackView,
    BankedMultipleChoiceView,
    QuestionCountView,
)
from tests.integration.skill_checks.helpers import MINUTE, NOW, ids
from tests.question_bank import CREATED_AT, questions

pytestmark = pytest.mark.anyio


async def bank(sessions, skill: int, level: int = 1, *, at: datetime = CREATED_AT, **counts: int):
    """Bank `mc` and `eb` questions for an increment, none of a kind left out, as if stored at
    `at`: the MC ones, then the EB ones.
    """
    rows = questions(skill, level, mc=counts.get("mc", 0), eb=counts.get("eb", 0))
    for row in rows:
        row.created_at = at
    async with sessions.begin() as session:
        session.add_all(rows)
    return rows


async def listed(sessions, limit=20, cursor=None, **filters):
    async with sessions() as session:
        return await list_questions(
            session, filters.get("skill"), filters.get("level"), filters.get("kind"), limit, cursor
        )


def newest_first(*rows: QuestionRow):
    """The ids of questions stored at the same time, in the list's order."""
    return sorted(ids(rows), reverse=True)


async def test_a_question_is_listed_with_its_key_or_its_rubric_v4(sessions, skill):
    (multiple_choice,) = await bank(sessions, skill, 2, mc=1)
    (explain_back,) = await bank(sessions, skill, 2, eb=1, at=CREATED_AT - MINUTE)

    page = await listed(sessions, skill=skill)

    assert page.next_cursor is None
    assert [item.model_dump() for item in page.items] == [
        {
            "id": multiple_choice.id,
            "skill": skill,
            "level": 2,
            "kind": "mc",
            "prompt": "MC question 1",
            "createdAt": CREATED_AT,
            "options": [
                {"text": "Option 0", "correct": True, "misconception": None},
                {"text": "Option 1", "correct": False, "misconception": "Misconception 1"},
                {"text": "Option 2", "correct": False, "misconception": "Misconception 2"},
                {"text": "Option 3", "correct": False, "misconception": "Misconception 3"},
            ],
        },
        {
            "id": explain_back.id,
            "skill": skill,
            "level": 2,
            "kind": "eb",
            "prompt": "EB question 1",
            "createdAt": CREATED_AT - MINUTE,
            "criteria": [
                {"id": "K1", "text": "Criterion 1", "points": 2},
                {"id": "K2", "text": "Criterion 2", "points": 1},
                {"id": "K3", "text": "Criterion 3", "points": 1},
            ],
        },
    ]
    assert isinstance(page.items[0], BankedMultipleChoiceView)
    assert isinstance(page.items[1], BankedExplainBackView)


async def test_the_list_can_be_narrowed_to_a_skill_a_level_and_a_kind(
    private_sessions, skill, other_skill
):
    mc_1, eb_1 = await bank(private_sessions, skill, 1, mc=1, eb=1)
    (mc_2,) = await bank(private_sessions, skill, 2, mc=1)
    (other_eb,) = await bank(private_sessions, other_skill, 1, eb=1)

    async def found(**filters):
        return ids((await listed(private_sessions, **filters)).items)

    assert await found() == newest_first(mc_1, eb_1, mc_2, other_eb)
    assert await found(skill=skill) == newest_first(mc_1, eb_1, mc_2)
    assert await found(level=1) == newest_first(mc_1, eb_1, other_eb)
    assert await found(kind="eb") == newest_first(eb_1, other_eb)
    assert await found(skill=skill, level=1, kind="mc") == [mc_1.id]
    assert await found(skill=other_skill, kind="mc") == []
    # A skill the Skill Graph doesn't have matches nothing (api.md §2.1).
    assert await found(skill=other_skill + 1) == []


async def test_pages_stay_stable_when_a_question_is_stored_between_page_reads(sessions, skill):
    (oldest,) = await bank(sessions, skill, mc=1, at=NOW)
    (middle,) = await bank(sessions, skill, eb=1, at=NOW + MINUTE)
    (newest,) = await bank(sessions, skill, mc=1, at=NOW + 2 * MINUTE)
    first_page = await listed(sessions, limit=2, skill=skill)

    (late,) = await bank(sessions, skill, eb=1, at=NOW + 5 * MINUTE)
    second_page = await listed(sessions, limit=2, cursor=first_page.next_cursor, skill=skill)

    assert ids(first_page.items) == [newest.id, middle.id]
    assert ids(second_page.items) == [oldest.id]
    assert second_page.next_cursor is None
    assert ids((await listed(sessions, skill=skill)).items) == [
        late.id,
        newest.id,
        middle.id,
        oldest.id,
    ]


async def test_questions_stored_at_the_same_time_page_by_id(sessions, skill):
    # One fill stores all its questions at the same time.
    stored = await bank(sessions, skill, mc=2, eb=1)

    pages = [await listed(sessions, limit=1, skill=skill)]
    while pages[-1].next_cursor:
        pages.append(await listed(sessions, 1, pages[-1].next_cursor, skill=skill))

    assert [ids(page.items) for page in pages] == [[row] for row in newest_first(*stored)]


async def test_the_counts_cover_every_increment_that_has_a_question_v4(
    private_sessions, skill, other_skill
):
    async def counted() -> list[QuestionCountView]:
        async with private_sessions() as session:
            return await count_questions(session)

    assert await counted() == []

    await bank(private_sessions, other_skill, 1, eb=4)
    await bank(private_sessions, skill, 2, mc=1, eb=2)
    await bank(private_sessions, skill, 1, mc=3)

    # By skill, then level; `other_skill` is the higher id. A kind with no question reads 0.
    assert [row.model_dump() for row in await counted()] == [
        {"skill": skill, "level": 1, "mc": 3, "eb": 0},
        {"skill": skill, "level": 2, "mc": 1, "eb": 2},
        {"skill": other_skill, "level": 1, "mc": 0, "eb": 4},
    ]
