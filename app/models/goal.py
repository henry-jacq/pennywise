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
    # An investment kept in this account. The goal then holds what the account is worth.
    account_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("accounts.id")), unique=True
    )

    account: Mapped[Optional["Account"]] = relationship()
    contributions: Mapped[List["GoalContribution"]] = relationship(
        back_populates="goal", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("target_amount_paise > 0", name="target_positive"),
    )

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
    # Set when the money came from the reserve or went there, so it is not this month's income.
    reserve_entry_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("reserve_entries.id")), unique=True
    )
    month: Mapped[str] = mapped_column(String(7), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)

    goal: Mapped["Goal"] = relationship(back_populates="contributions")
    transaction: Mapped[Optional["Transaction"]] = relationship()
    reserve_entry: Mapped[Optional["ReserveEntry"]] = relationship(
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
    
    