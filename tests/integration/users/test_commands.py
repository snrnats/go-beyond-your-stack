import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from go_beyond_your_stack.users.commands import lock_user
from go_beyond_your_stack.users.models import UserRow

pytestmark = pytest.mark.anyio


async def test_lock_user_creates_the_user_once(sessions, user_id):
    for _ in range(2):
        async with sessions.begin() as session:
            await lock_user(session, user_id)

    async with sessions() as session:
        ids = await session.scalars(select(UserRow.id).where(UserRow.id == user_id))
        assert list(ids) == [user_id]


async def test_lock_user_holds_the_row_lock_until_the_transaction_ends(sessions, user_id):
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions.begin() as holder:
        await lock_user(holder, user_id)
        async with sessions() as other:
            locked = select(UserRow.id).where(UserRow.id == user_id).with_for_update(nowait=True)
            with pytest.raises(OperationalError, match="could not obtain lock"):
                await other.execute(locked)

    async with sessions.begin() as other:
        await other.execute(text("SET LOCAL lock_timeout = '1s'"))
        await lock_user(other, user_id)
