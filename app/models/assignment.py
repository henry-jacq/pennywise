from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import BigInteger, CheckConstraint, Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, fk, MONTH_REGEX


class Assignment(TimestampMixin, Base):
    """Money left over from closed months, given to one goal or envelope."""

    __tablename__ = "assignments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    assigned_on: Mapped[date] = mapped_column(Date)
    # The newest closed month at that time. It tells which closes came before this.
    after_month: Mapped[str] = mapped_column(String(7), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    goal_id: Mapped[Optional[int]] = mapped_column(ForeignKey(fk("goals.id")))
    envelope_id: Mapped[Optional[int]] = mapped_column(ForeignKey(fk("envelopes.id")))

    goal: Mapped[Optional["Goal"]] = relationship()
    envelope: Mapped[Optional["Envelope"]] = relationship()
    contribution: Mapped[Optional["GoalContribution"]] = relationship(
        back_populates="assignment"
    )

    __table_args__ = (
        CheckConstraint(f"after_month ~ '{MONTH_REGEX}'", name="after_month_format"),
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint("num_nonnulls(goal_id, envelope_id) = 1", name="one_target"),
    )

    def __repr__(self) -> str:
        return f"<Assignment {self.assigned_on} {self.amount_paise}>"
