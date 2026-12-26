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
from models.base import Base, TimestampMixin, fk

from models.category import ExpenseCategory
from models.transaction import Transaction

class Envelope(TimestampMixin, Base):
    """A sinking fund: contribute monthly, draw down irregularly."""

    __tablename__ = "envelopes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey(fk("expense_categories.id"))
    )
    monthly_contribution_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    target_balance_paise: Mapped[Optional[int]] = mapped_column(BigInteger)
    current_balance_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    allow_negative: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    category: Mapped["ExpenseCategory"] = relationship(
        back_populates="envelopes"
    )
    transactions: Mapped[List["Transaction"]] = relationship(
        back_populates="envelope"
    )

    __table_args__ = (
        CheckConstraint(
            "monthly_contribution_paise >= 0", name="contribution_non_negative"
        ),
    )

    def __repr__(self) -> str:
        return f"<Envelope {self.name}>"
    
