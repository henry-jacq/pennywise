from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    String,
    Text,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, TimestampMixin, enum_col, fk, MONTH_REGEX

from .enums import GoalKind

class Goal(TimestampMixin, Base):
    __tablename__ = "goals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[GoalKind] = enum_col(GoalKind)
    target_amount_paise: Mapped[int] = mapped_column(BigInteger)
    current_amount_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    monthly_contribution_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    target_date: Mapped[Optional[date]] = mapped_column(Date)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    contributions: Mapped[List["GoalContribution"]] = relationship(
        back_populates="goal", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("target_amount_paise > 0", name="target_positive"),
    )

    @property
    def remaining_paise(self) -> int:
        return max(self.target_amount_paise - self.current_amount_paise, 0)

    def months_to_target(
        self, observed_monthly_paise: Optional[int] = None
    ) -> Optional[int]:
        """ETA from the *observed* pace, falling back to the planned one."""
        remaining = self.remaining_paise
        if remaining == 0:
            return 0
        pace = observed_monthly_paise
        if pace is None:
            pace = self.monthly_contribution_paise
        if pace <= 0:
            return None
        return -(-remaining // pace)

    def __repr__(self) -> str:
        return f"<Goal {self.name}>"


class GoalContribution(TimestampMixin, Base):
    __tablename__ = "goal_contributions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    goal_id: Mapped[int] = mapped_column(
        ForeignKey(fk("goals.id"), ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("transactions.id"))
    )
    # Set when the money was left over from closed months, not taken from this one.
    assignment_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("assignments.id")), unique=True
    )
    month: Mapped[str] = mapped_column(String(7), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)

    goal: Mapped["Goal"] = relationship(back_populates="contributions")
    transaction: Mapped[Optional["Transaction"]] = relationship()
    assignment: Mapped[Optional["Assignment"]] = relationship(
        back_populates="contribution"
    )

    __table_args__ = (
        CheckConstraint(f"month ~ '{MONTH_REGEX}'", name="month_format"),
        CheckConstraint(
            "amount_paise <> 0", name="contribution_non_zero"
        ),
    )

    def __repr__(self) -> str:
        return f"<GoalContribution goal={self.goal_id} {self.month}>"
    
    