from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from models.base import Base, TimestampMixin, enum_col

from models.enums import AccountType
from models.transaction import Transaction
from models.subscription import Subscription
from models.income import IncomeSource

class Account(TimestampMixin, Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    type: Mapped[AccountType] = enum_col(AccountType, default=AccountType.bank)
    opening_balance_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text)

    income_sources: Mapped[List["IncomeSource"]] = relationship(
        back_populates="account"
    )
    subscriptions: Mapped[List["Subscription"]] = relationship(
        back_populates="account"
    )
    transactions: Mapped[List["Transaction"]] = relationship(
        back_populates="account", foreign_keys="Transaction.account_id"
    )

    def __repr__(self) -> str:
        return f"<Account {self.name}>"
