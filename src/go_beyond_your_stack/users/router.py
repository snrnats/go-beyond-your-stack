from fastapi import APIRouter, status

from go_beyond_your_stack.db import SessionDep
from go_beyond_your_stack.users.commands import erase_user
from go_beyond_your_stack.users.dependencies import UserIdPath

router = APIRouter(prefix="/users/{userId}", tags=["users"])


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(user_id: UserIdPath, session: SessionDep) -> None:
    """Erase all of the user's learning data; erasing again also succeeds (P6, §3.5)."""
    await erase_user(session, user_id)
