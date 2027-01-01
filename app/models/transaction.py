from __future__ import annotations

from datetime import date
from typing import List, Optional

from sqlalchemy import (
    ARRAY,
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
from .base import Base, TimestampMixin, enum_col, fk

from .enums import TxnDirection


class Transaction(TimestampMixin, Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey(fk("accounts.id")))
    direction: Mapped[TxnDirection] = enum_col(TxnDirection)
    amount_paise: Mapped[int] = mapped_column(BigInteger)

    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("expense_categories.id"))
    )
    subscription_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("subscriptions.id"))
    )
    income_source_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("income_sources.id"))
    )
    counter_account_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("accounts.id"))
    )

    # How many months this expense is for. Empty for an ordinary expense.
    spread_months: Mapped[Optional[int]] = mapped_column(Integer)
    tags: Mapped[Optional[List[str]]] = mapped_column(ARRAY(String(30)))
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_reconciled: Mapped[bool] = mapped_column(Boolean, default=False)

    account: Mapped["Account"] = relationship(
        back_populates="transactions", foreign_keys=[account_id]
    )
    counter_account: Mapped[Optional["Account"]] = relationship(
        foreign_keys=[counter_account_id]
    )
    category: Mapped[Optional["ExpenseCategory"]] = relationship()
    subscription: Mapped[Optional["Subscription"]] = relationship(
        back_populates="transactions"
    )
    income_source: Mapped[Optional["IncomeSource"]] = relationship(
        back_populates="transactions"
    )
    billing_cycle: Mapped[Optional["BillingCycle"]] = relationship(
        back_populates="transaction"
    )
    # Set when the reserve paid for this, so it is not part of the month's own spending.
    # Loaded for all transactions of a query at once, as a month asks each of them.
    reserve_entry: Mapped[Optional["ReserveEntry"]] = relationship(
        back_populates="transaction", lazy="selectin"
    )

    __table_args__ = (
        CheckConstraint("amount_paise > 0", name="amount_positive"),
        CheckConstraint(
            "spread_months IS NULL OR spread_months > 1", name="spread_months_several"
        ),
        CheckConstraint(
            "(direction <> 'transfer') OR (counter_account_id IS NOT NULL)",
            name="transfer_needs_counter_account",
        ),
        CheckConstraint(
            "counter_account_id IS NULL OR counter_account_id <> account_id",
            name="transfer_accounts_differ",
        ),
    )

    def __repr__(self) -> str:
        return f"<Transaction {self.txn_date} {self.direction} {self.amount_paise}>"

