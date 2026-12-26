from typing import List, Optional

from sqlalchemy import (
    Boolean,
    ForeignKey,
    String,
)

from sqlalchemy.orm import Mapped, mapped_column, relationship
from models.base import Base, TimestampMixin, enum_col, fk

from models.enums import CategoryKind
from models.envelope import Envelope
from models.subscription import Subscription


class ExpenseCategory(TimestampMixin, Base):
    __tablename__ = "expense_categories"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    parent_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("expense_categories.id"))
    )
    kind: Mapped[CategoryKind] = enum_col(CategoryKind)
    is_amortized: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    parent: Mapped[Optional["ExpenseCategory"]] = relationship(
        back_populates="children", remote_side="ExpenseCategory.id"
    )
    children: Mapped[List["ExpenseCategory"]] = relationship(
        back_populates="parent"
    )
    envelopes: Mapped[List["Envelope"]] = relationship(back_populates="category")
    subscriptions: Mapped[List["Subscription"]] = relationship(
        back_populates="category"
    )

    def __repr__(self) -> str:
        return f"<ExpenseCategory {self.name}>"
    