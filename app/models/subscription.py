from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)

from sqlalchemy.ext.hybrid import hybrid_property

from sqlalchemy.orm import Mapped, mapped_column, relationship
from .base import Base, TimestampMixin, enum_col, fk

from .enums import (
    BillingIntervalUnit, CycleStatus, PriceChangeReason, 
    PaymentMode, LapseImpact, SubscriptionStatus
)


class Subscription(TimestampMixin, Base):
    """A recurring commitment: identity and cadence only.

    Price lives in `SubscriptionPrice` (it changes over time) and each
    billing occurrence lives in `BillingCycle` (generated forward).

    It is a cost in a category, or a regular investment (SIP) that moves money to an account.
    """

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    provider: Mapped[Optional[str]] = mapped_column(String(80))
    category_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("expense_categories.id"))
    )
    investment_id: Mapped[Optional[int]] = mapped_column(ForeignKey(fk("accounts.id")))
    account_id: Mapped[int] = mapped_column(ForeignKey(fk("accounts.id")))

    # Cadence: how often you are billed.
    billing_interval_count: Mapped[int] = mapped_column(Integer, default=1)
    billing_interval_unit: Mapped[BillingIntervalUnit] = enum_col(
        BillingIntervalUnit, default=BillingIntervalUnit.month
    )
    # Coverage: how many months one payment actually buys. Usually equal to
    # the billing interval, but diverges for bonus months and annual plans.
    coverage_months: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=1)

    anchor_date: Mapped[date] = mapped_column(Date)
    payment_mode: Mapped[PaymentMode] = enum_col(
        PaymentMode, default=PaymentMode.auto_debit
    )
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[SubscriptionStatus] = enum_col(
        SubscriptionStatus, default=SubscriptionStatus.active, index=True
    )
    trial_end_date: Mapped[Optional[date]] = mapped_column(Date)
    grace_days: Mapped[int] = mapped_column(Integer, default=0)
    lapse_impact: Mapped[LapseImpact] = enum_col(
        LapseImpact, default=LapseImpact.none
    )
    reminder_days_before: Mapped[int] = mapped_column(Integer, default=3)
    utilization: Mapped[Optional[int]] = mapped_column(Integer)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    cancelled_at: Mapped[Optional[date]] = mapped_column(Date)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(Text)

    category: Mapped[Optional["ExpenseCategory"]] = relationship(
        back_populates="subscriptions"
    )
    investment: Mapped[Optional["Account"]] = relationship(foreign_keys=[investment_id])
    account: Mapped["Account"] = relationship(
        back_populates="subscriptions", foreign_keys=[account_id]
    )
    prices: Mapped[List["SubscriptionPrice"]] = relationship(
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="SubscriptionPrice.effective_from",
    )
    cycles: Mapped[List["BillingCycle"]] = relationship(
        back_populates="subscription",
        cascade="all, delete-orphan",
        order_by="BillingCycle.cycle_index",
    )
    transactions: Mapped[List["Transaction"]] = relationship(
        back_populates="subscription"
    )

    __table_args__ = (
        CheckConstraint(
            "billing_interval_count > 0", name="billing_interval_positive"
        ),
        CheckConstraint("coverage_months > 0", name="coverage_months_positive"),
        CheckConstraint("num_nonnulls(category_id, investment_id) = 1", name="one_purpose"),
        CheckConstraint("grace_days >= 0", name="grace_days_non_negative"),
        CheckConstraint(
            "utilization IS NULL OR (utilization BETWEEN 1 AND 5)",
            name="utilization_in_range",
        ),
    )

    def current_price_paise(self, as_of: Optional[date] = None) -> Optional[int]:
        """Resolve the price in force on a given date."""
        as_of = as_of or date.today()
        for price in self.prices:
            if price.effective_from <= as_of and (
                price.effective_to is None or as_of <= price.effective_to
            ):
                return price.amount_paise
        return None

    def monthly_accrual_paise(self, as_of: Optional[date] = None) -> int:
        """Amortized monthly cost: price / coverage_months."""
        return self._cost_paise(1, as_of)

    def annual_cost_paise(self, as_of: Optional[date] = None) -> int:
        return self._cost_paise(12, as_of)

    def _cost_paise(self, months: int, as_of: Optional[date]) -> int:
        price = self.current_price_paise(as_of)
        if price is None:
            return 0
        cost = Decimal(price * months) / self.coverage_months
        return int(cost.quantize(Decimal(1), rounding=ROUND_HALF_UP))

    def __repr__(self) -> str:
        return f"<Subscription {self.name} {self.status}>"


class SubscriptionPrice(TimestampMixin, Base):
    """Versioned price. A subscription's amount is a history, not a value."""

    __tablename__ = "subscription_prices"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey(fk("subscriptions.id"), ondelete="CASCADE"), index=True
    )
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[Optional[date]] = mapped_column(Date)
    reason: Mapped[PriceChangeReason] = enum_col(
        PriceChangeReason, default=PriceChangeReason.initial
    )
    notes: Mapped[Optional[str]] = mapped_column(Text)

    subscription: Mapped["Subscription"] = relationship(back_populates="prices")

    __table_args__ = (
        CheckConstraint("amount_paise >= 0", name="price_non_negative"),
        CheckConstraint(
            "effective_to IS NULL OR effective_to >= effective_from",
            name="price_window_ordered",
        ),
        UniqueConstraint(
            "subscription_id", "effective_from", name="uq_price_window_start"
        ),
        Index("ix_subscription_prices_lookup", "subscription_id",
              "effective_from"),
    )

    def __repr__(self) -> str:
        return f"<SubscriptionPrice sub={self.subscription_id} from={self.effective_from}>"


class BillingCycle(TimestampMixin, Base):
    """One generated billing occurrence. The engine's real output.

    Renewal calendar, cash-spike warnings, missed-payment detection, price
    drift and amortization are all queries over this table.
    """

    __tablename__ = "billing_cycles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey(fk("subscriptions.id"), ondelete="CASCADE"), index=True
    )
    cycle_index: Mapped[int] = mapped_column(Integer)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    expected_amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[CycleStatus] = enum_col(
        CycleStatus, default=CycleStatus.upcoming, index=True
    )
    transaction_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey(fk("transactions.id")), unique=True
    )
    actual_amount_paise: Mapped[Optional[int]] = mapped_column(BigInteger)
    paid_on: Mapped[Optional[date]] = mapped_column(Date)

    subscription: Mapped["Subscription"] = relationship(back_populates="cycles")
    transaction: Mapped[Optional["Transaction"]] = relationship(
        back_populates="billing_cycle"
    )
    accruals: Mapped[List["Accrual"]] = relationship(
        back_populates="billing_cycle"
    )

    __table_args__ = (
        UniqueConstraint(
            "subscription_id", "cycle_index", name="uq_cycle_index"
        ),
        CheckConstraint("cycle_index > 0", name="cycle_index_positive"),
        CheckConstraint(
            "period_end >= period_start", name="cycle_window_ordered"
        ),
        CheckConstraint(
            "expected_amount_paise >= 0", name="expected_amount_non_negative"
        ),
    )

    @hybrid_property
    def variance_paise(self) -> Optional[int]:
        """Actual minus expected. Non-zero means a silent price change."""
        if self.actual_amount_paise is None:
            return None
        return self.actual_amount_paise - self.expected_amount_paise

    def __repr__(self) -> str:
        return f"<BillingCycle sub={self.subscription_id} #{self.cycle_index} due={self.due_date}>"

