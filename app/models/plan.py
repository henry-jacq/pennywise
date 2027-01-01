from __future__ import annotations

from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, TimestampMixin, enum_col, fk, MONTH_REGEX

from .enums import PlanStatus, PlanTargetType


class AllocationPlan(TimestampMixin, Base):
    """A month's zero-based plan. The lines and the reserve must sum to allocatable income."""

    __tablename__ = "allocation_plans"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    month: Mapped[str] = mapped_column(String(7), unique=True, index=True)
    allocatable_income_paise: Mapped[int] = mapped_column(BigInteger)
    # What you mean to keep. The close adds what is really left over.
    reserve_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[PlanStatus] = enum_col(PlanStatus, default=PlanStatus.draft)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    lines: Mapped[List["PlanLine"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(f"month ~ '{MONTH_REGEX}'", name="month_format"),
        CheckConstraint(
            "allocatable_income_paise >= 0", name="allocatable_non_negative"
        ),
        CheckConstraint("reserve_paise >= 0", name="reserve_non_negative"),
    )

    @property
    def allocated_paise(self) -> int:
        return self.reserve_paise + sum(line.amount_paise for line in self.lines)

    @property
    def unallocated_paise(self) -> int:
        """Must be exactly zero before a plan can go active."""
        return self.allocatable_income_paise - self.allocated_paise

    def __repr__(self) -> str:
        return f"<AllocationPlan {self.month} {self.status}>"


class PlanLine(Base):
    __tablename__ = "plan_lines"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    plan_id: Mapped[int] = mapped_column(
        ForeignKey(fk("allocation_plans.id"), ondelete="CASCADE"), index=True
    )
    target_type: Mapped[PlanTargetType] = enum_col(PlanTargetType)
    target_id: Mapped[int] = mapped_column(Integer)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    note: Mapped[Optional[str]] = mapped_column(Text)

    plan: Mapped["AllocationPlan"] = relationship(back_populates="lines")

    __table_args__ = (
        UniqueConstraint(
            "plan_id", "target_type", "target_id", name="uq_plan_target"
        ),
        CheckConstraint("amount_paise >= 0", name="line_non_negative"),
    )

    def __repr__(self) -> str:
        return f"<PlanLine {self.target_type}:{self.target_id} {self.amount_paise}>"

