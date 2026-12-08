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
