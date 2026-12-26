from __future__ import annotations

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class SyncState(Base):
    """Which shared version this database holds. One row, and never part of the shared data."""

    __tablename__ = "sync_state"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False, default=1)
    version_id: Mapped[str] = mapped_column(String(32))
    data_digest: Mapped[str] = mapped_column(String(64))

    __table_args__ = (CheckConstraint("id = 1", name="only_one_row"),)
