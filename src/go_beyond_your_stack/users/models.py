from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from go_beyond_your_stack.db import Base


class UserRow(Base):
    """A user id this service has seen a write for. The user API owns the User itself (P1)."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
