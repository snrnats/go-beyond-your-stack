from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.users.models import UserRow


async def lock_user(session: AsyncSession, user_id: str) -> None:
    """Create the user's row on their first write, and lock it until the transaction ends.

    Every write use case calls this first, so writes for one user run one at a time
    (architecture decision 3). It is one statement: inserting, or updating the existing row
    on conflict, locks the row, so nothing can delete it between a check and the lock.
    """
    upsert = insert(UserRow).values(id=user_id)
    await session.execute(
        upsert.on_conflict_do_update(index_elements=[UserRow.id], set_={"id": upsert.excluded.id})
    )


async def lock_existing_user(session: AsyncSession, user_id: str) -> bool:
    """Lock the user's row until the transaction ends, without creating it; False when the
    service keeps no data for the user.

    For a write no request of the user set off, such as a grading result that arrives after
    the user was erased (api.md §3.5): it must not bring the user back.
    """
    locked = await session.scalar(select(UserRow.id).where(UserRow.id == user_id).with_for_update())
    return locked is not None


async def erase_user(session: AsyncSession, user_id: str) -> None:
    """Erase all of the user's learning data in one transaction (P6); a user with none is fine.

    Like every write, it takes the user lock first, so it waits for an in-flight write of the
    same user, even a first one that hasn't committed its row yet. Deleting the row in the same
    transaction then cascades to everything that hangs from it, so nothing is left behind.
    """
    async with session.begin():
        await lock_user(session, user_id)
        await session.execute(delete(UserRow).where(UserRow.id == user_id))
