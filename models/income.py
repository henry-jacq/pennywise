from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKey,
    String,
    Text,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from models.base import Base, TimestampMixin, enum_col, fk

from models.enums import AllocationPolicy, IncomeCadence, IncomeKind
from models.account import Account
from models.transaction import Transaction


class IncomeSource(TimestampMixin, Base):
    __tablename__ = "income_sources"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    kind: Mapped[IncomeKind] = enum_col(IncomeKind)
    account_id: Mapped[int] = mapped_column(ForeignKey(fk("accounts.id")))
    expected_amount_paise: Mapped[int] = mapped_column(BigInteger)
    cadence: Mapped[IncomeCadence] = enum_col(
        IncomeCadence, default=IncomeCadence.monthly
    )
    allocation_policy: Mapped[AllocationPolicy] = enum_col(
        AllocationPolicy, default=AllocationPolicy.allocated
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    account: Mapped["Account"] = relationship(back_populates="income_sources")
    transactions: Mapped[List["Transaction"]] = relationship(
        back_populates="income_source"
    )

    __table_args__ = (
        CheckConstraint(
            "expected_amount_paise >= 0", name="expected_amount_non_negative"
        ),
    )

    def __repr__(self) -> str:
        return f"<IncomeSource {self.name} {self.allocation_policy}>"


