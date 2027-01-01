from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import BigInteger, CheckConstraint, Date, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, fk, MONTH_REGEX


class ReserveEntry(TimestampMixin, Base):
    """Money that went into or out of the reserve. The reserve holds the sum of all entries."""

    __tablename__ = "reserve_entries"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    entry_date: Mapped[date] = mapped_column(Date, index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    # Set when a closed month left this over. Negative when it used more than it received.
    month: Mapped[Optional[str]] = mapped_column(String(7), unique=True)
    # The expense that was paid from the reserve, or the transfer that invested it.
    transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("transactions.id")), unique=True
    )
    note: Mapped[Optional[str]] = mapped_column(Text)

    transaction: Mapped[Optional["Transaction"]] = relationship(
        back_populates="reserve_entry"
    )
    # Money given to a goal, or money an emergency fund no longer needs.
    contribution: Mapped[Optional["GoalContribution"]] = relationship(
        back_populates="reserve_entry"
    )

    __table_args__ = (
        CheckConstraint(f"month ~ '{MONTH_REGEX}'", name="month_format"),
        CheckConstraint("amount_paise <> 0", name="amount_non_zero"),
    )

    def __repr__(self) -> str:
        return f"<ReserveEntry {self.entry_date} {self.amount_paise}>"
