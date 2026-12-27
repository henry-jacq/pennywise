from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import BigInteger, CheckConstraint, Date, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TimestampMixin, fk


class Valuation(TimestampMixin, Base):
    """What a broker account was worth at the end of a day."""

    __tablename__ = "valuations"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(ForeignKey(fk("accounts.id")), index=True)
    valued_on: Mapped[date] = mapped_column(Date)
    value_paise: Mapped[int] = mapped_column(BigInteger)
    # Why the value changed. Empty for values recorded before notes existed.
    note: Mapped[Optional[str]] = mapped_column(Text)

    account: Mapped["Account"] = relationship()

    __table_args__ = (
        UniqueConstraint("account_id", "valued_on", name="uq_valuation_day"),
        CheckConstraint("value_paise >= 0", name="value_non_negative"),
    )

    def __repr__(self) -> str:
        return f"<Valuation account={self.account_id} {self.valued_on}>"
