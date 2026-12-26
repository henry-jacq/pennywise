from typing import Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from models.base import Base, TimestampMixin, enum_col, fk, MONTH_REGEX

from models.enums import AccrualSourceType
from models.subscription import BillingCycle


class Accrual(TimestampMixin, Base):
    """Amortized monthly ledger: what your life actually costs per month."""

    __tablename__ = "accruals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_type: Mapped[AccrualSourceType] = enum_col(AccrualSourceType)
    source_id: Mapped[int] = mapped_column(Integer)
    billing_cycle_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("billing_cycles.id"), ondelete="CASCADE")
    )
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("expense_categories.id"))
    )
    month: Mapped[str] = mapped_column(String(7), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)

    billing_cycle: Mapped[Optional["BillingCycle"]] = relationship(
        back_populates="accruals"
    )

    __table_args__ = (
        CheckConstraint(f"month ~ '{MONTH_REGEX}'", name="month_format"),
        Index("ix_accruals_source", "source_type", "source_id", "month"),
    )

    def __repr__(self) -> str:
        return f"<Accrual {self.month} {self.source_type}:{self.source_id}>"

