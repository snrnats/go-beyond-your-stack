from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skills.commands import record_verification, update_skills
from go_beyond_your_stack.skills.models import SkillEntryRow, VerificationRow
from go_beyond_your_stack.skills.queries import list_skill_entries
from go_beyond_your_stack.skills.schemas import SkillEntryView
from go_beyond_your_stack.skills.skill_entries import SkillChange
from go_beyond_your_stack.users.commands import lock_user
from go_beyond_your_stack.users.models import UserRow

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


async def saved_entries(sessions, user_id) -> list[SkillEntryView]:
    async with sessions() as session:
        return await list_skill_entries(session, user_id)


async def test_update_skills_saves_the_entries_and_creates_the_user(sessions, skill_graph, user_id):
    async with sessions() as session:
        returned = await update_skills(
            session, skill_graph, user_id, [SkillChange(1, 3, 5), SkillChange(3, 1)]
        )

    assert returned == [
        SkillEntryView(skill=1, level=3, years=5, source="stated", verified_level=None),
        SkillEntryView(skill=3, level=1, years=0, source="stated", verified_level=None),
    ]
    assert await saved_entries(sessions, user_id) == returned
    async with sessions() as session:
        assert await session.get(UserRow, user_id) is not None


async def test_update_skills_removes_level_0_and_keeps_unlisted_skills(
    sessions, skill_graph, user_id
):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 3), SkillChange(2, 2)])
    async with sessions() as session:
        returned = await update_skills(
            session, skill_graph, user_id, [SkillChange(1, 0), SkillChange(3, 4, 2)]
        )

    assert returned == [
        SkillEntryView(skill=2, level=2, years=0, source="stated", verified_level=None),
        SkillEntryView(skill=3, level=4, years=2, source="stated", verified_level=None),
    ]
    assert await saved_entries(sessions, user_id) == returned


async def test_update_skills_can_remove_every_entry(sessions, skill_graph, user_id):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 3)])
    async with sessions() as session:
        returned = await update_skills(session, skill_graph, user_id, [SkillChange(1, 0)])

    assert returned == []
    assert await saved_entries(sessions, user_id) == []


async def test_update_skills_keeps_years_that_are_left_out(sessions, skill_graph, user_id):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 2, 6)])
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 3), SkillChange(2, 1)])

    assert await saved_entries(sessions, user_id) == [
        SkillEntryView(skill=1, level=3, years=6, source="stated", verified_level=None),
        SkillEntryView(skill=2, level=1, years=0, source="stated", verified_level=None),
    ]


async def test_update_skills_waits_for_the_user_lock(sessions, database_url, skill_graph, user_id):
    # The other session gives up on a held lock instead of waiting for it.
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    async with sessions.begin() as holder:
        await lock_user(holder, user_id)
        async with AsyncSession(impatient) as other:
            with pytest.raises(OperationalError, match="lock timeout"):
                await update_skills(other, skill_graph, user_id, [SkillChange(1, 2)])
    await impatient.dispose()

    assert await saved_entries(sessions, user_id) == []


async def test_update_skills_makes_a_path_entry_stated(sessions, skill_graph, user_id):
    async with sessions.begin() as session:
        await lock_user(session, user_id)
        session.add(SkillEntryRow(user_id=user_id, skill_id=2, level=3, years=1, source="path"))

    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(2, 3, 1)])

    assert await saved_entries(sessions, user_id) == [
        SkillEntryView(skill=2, level=3, years=1, source="stated", verified_level=None)
    ]


async def test_an_invalid_change_saves_nothing(sessions, skill_graph, user_id):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 2)])

    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await update_skills(
                session, skill_graph, user_id, [SkillChange(1, 4), SkillChange(99, 1)]
            )

    assert raised.value.code == "validation-failed"
    assert await saved_entries(sessions, user_id) == [
        SkillEntryView(skill=1, level=2, years=0, source="stated", verified_level=None)
    ]


async def test_an_invalid_first_change_creates_no_user(sessions, skill_graph, user_id):
    async with sessions() as session:
        with pytest.raises(ProblemError):
            await update_skills(session, skill_graph, user_id, [SkillChange(99, 1)])

    async with sessions() as session:
        assert await session.get(UserRow, user_id) is None


@pytest.mark.parametrize(
    ("level", "years", "source"),
    [(0, 0, "stated"), (5, 0, "stated"), (1, -1, "stated"), (1, 0, "guessed")],
)
async def test_the_database_rejects_an_invalid_entry(sessions, user_id, level, years, source):
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions() as session:
        session.add(
            SkillEntryRow(user_id=user_id, skill_id=1, level=level, years=years, source=source)
        )
        with pytest.raises(IntegrityError, match="ck_skill_entries_"):
            await session.commit()


async def test_entries_need_a_user(sessions, user_id):
    async with sessions() as session:
        session.add(SkillEntryRow(user_id=user_id, skill_id=1, level=1, years=0, source="stated"))
        with pytest.raises(IntegrityError, match="fk_skill_entries_user_id_users"):
            await session.commit()


async def test_entries_are_deleted_with_their_user(sessions, skill_graph, user_id):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 2)])

    async with sessions.begin() as session:
        await session.delete(await session.get_one(UserRow, user_id))

    async with sessions() as session:
        rows = await session.scalars(select(SkillEntryRow).where(SkillEntryRow.user_id == user_id))
        assert list(rows) == []


async def verify(sessions, user_id, skill: int, level: int, at=NOW) -> None:
    """Record a Verification as the grading of a passed skill check does: under the user lock."""
    async with sessions.begin() as session:
        await lock_user(session, user_id)
        await record_verification(session, user_id, skill, level, at)


async def saved_verifications(sessions, user_id) -> list[tuple[int, int, datetime]]:
    async with sessions() as session:
        rows = await session.scalars(
            select(VerificationRow)
            .where(VerificationRow.user_id == user_id)
            .order_by(VerificationRow.skill_id, VerificationRow.level)
        )
        return [(row.skill_id, row.level, row.verified_at) for row in rows]


async def test_a_verification_is_recorded_once_per_skill_and_level_and_keeps_its_first_date_v16(
    sessions, user_id
):
    await verify(sessions, user_id, 1, 2)
    await verify(sessions, user_id, 1, 3, NOW + timedelta(days=1))

    await verify(sessions, user_id, 1, 2, NOW + timedelta(days=2))

    assert await saved_verifications(sessions, user_id) == [
        (1, 2, NOW),
        (1, 3, NOW + timedelta(days=1)),
    ]


async def test_a_skill_entry_shows_its_highest_current_verified_level(
    sessions, skill_graph, user_id
):
    for skill, level in ((1, 1), (1, 2), (1, 3), (2, 2), (3, 1)):
        await verify(sessions, user_id, skill, level)
    await verify(sessions, f"{user_id}-other", 2, 1)

    async with sessions() as session:
        changes = [SkillChange(1, 2), SkillChange(2, 1), SkillChange(3, 4)]
        returned = await update_skills(session, skill_graph, user_id, changes)

    # JavaScript is stated at 2, below its Verification for 3; TypeScript at 1, below its only one.
    assert [(entry.skill, entry.level, entry.verified_level) for entry in returned] == [
        (1, 2, 2),
        (2, 1, None),
        (3, 4, 1),
    ]
    assert await saved_entries(sessions, user_id) == returned


async def test_a_verification_shows_again_when_the_stated_level_is_back_at_it(
    sessions, skill_graph, user_id
):
    await verify(sessions, user_id, 1, 3)
    shown = []
    for level in (3, 2, 0, 4):
        async with sessions() as session:
            returned = await update_skills(session, skill_graph, user_id, [SkillChange(1, level)])
        shown.append([entry.verified_level for entry in returned])

    # Lowering the level, or removing the skill, hides the Verification; it stays in history.
    assert shown == [[3], [None], [], [3]]
    assert await saved_verifications(sessions, user_id) == [(1, 3, NOW)]


async def test_verifications_need_a_user_and_a_level_from_1_to_4(sessions, user_id):
    async with sessions() as session:
        session.add(VerificationRow(user_id=user_id, skill_id=1, level=1, verified_at=NOW))
        with pytest.raises(IntegrityError, match="fk_verifications_user_id_users"):
            await session.commit()
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions() as session:
        session.add(VerificationRow(user_id=user_id, skill_id=1, level=5, verified_at=NOW))
        with pytest.raises(IntegrityError, match="ck_verifications_level"):
            await session.commit()
