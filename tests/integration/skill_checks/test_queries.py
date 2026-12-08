import pytest

from go_beyond_your_stack.skill_checks.queries import list_skill_checks
from tests.integration.skill_checks.helpers import MINUTE, NOW, fill_bank, ids, new_goal, start

pytestmark = pytest.mark.anyio


async def history(sessions, user_id, limit, cursor=None):
    async with sessions() as session:
        return await list_skill_checks(session, user_id, None, None, limit, cursor)


async def test_history_pages_stay_stable_when_a_check_is_started_between_page_reads(
    sessions, skill_graph, user_id, skill, other_skill
):
    increments = [(skill, 1), (skill, 2), (other_skill, 1)]
    for increment in increments:
        await fill_bank(sessions, *increment)
    await new_goal(sessions, skill_graph, user_id)
    oldest, middle, newest = [
        await start(sessions, skill_graph, user_id, *increment, at=NOW + minutes * MINUTE)
        for minutes, increment in enumerate(increments)
    ]
    first_page = await history(sessions, user_id, limit=2)

    late = await start(sessions, skill_graph, user_id, skill, 1, at=NOW + 5 * MINUTE)
    second_page = await history(sessions, user_id, limit=2, cursor=first_page.next_cursor)

    assert ids(first_page.items) == [newest.id, middle.id]
    assert [(item.id, item.status) for item in second_page.items] == [(oldest.id, "abandoned")]
    assert second_page.next_cursor is None
    assert ids((await history(sessions, user_id, limit=10)).items) == [
        late.id,
        newest.id,
        middle.id,
        oldest.id,
    ]


async def test_checks_started_at_the_same_time_page_by_id(
    sessions, skill_graph, user_id, skill, other_skill
):
    increments = [(skill, 1), (skill, 2), (other_skill, 1)]
    for increment in increments:
        await fill_bank(sessions, *increment)
    await new_goal(sessions, skill_graph, user_id)
    started = [await start(sessions, skill_graph, user_id, *increment) for increment in increments]

    pages = [await history(sessions, user_id, limit=1)]
    while pages[-1].next_cursor:
        pages.append(await history(sessions, user_id, limit=1, cursor=pages[-1].next_cursor))

    assert [ids(page.items) for page in pages] == [
        [check_id] for check_id in sorted(ids(started), reverse=True)
    ]
