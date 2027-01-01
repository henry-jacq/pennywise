"""Validated input for seeding and planning.

Money is written in rupees and stored on these models as integer paise.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.core.money import format_inr, to_paise
from app.models.base import MONTH_REGEX
from app.models.enums import (
    AccountType,
    AllocationPolicy,
    BillingIntervalUnit,
    CategoryKind,
    GoalKind,
    IncomeCadence,
    IncomeKind,
    LapseImpact,
    PaymentMode,
    PlanTargetType,
    SubscriptionStatus,
)

Paise = Annotated[int, BeforeValidator(to_paise)]
NonNegativePaise = Annotated[Paise, Field(ge=0)]
PositivePaise = Annotated[Paise, Field(gt=0)]

AccountName = Annotated[str, Field(min_length=1, max_length=50)]
Name = Annotated[str, Field(min_length=1, max_length=80)]
Month = Annotated[str, Field(pattern=MONTH_REGEX)]


def _tidy_tag(value: object) -> object:
    return value.strip().removeprefix("#").lower() if isinstance(value, str) else value


# One word, so a tag never needs quotes: goa-trip.
Tag = Annotated[str, BeforeValidator(_tidy_tag), Field(max_length=30, pattern=r"^[\w-]+$")]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AccountCreate(InputModel):
    name: AccountName
    type: AccountType = AccountType.bank
    opening_balance: Paise = 0
    is_active: bool = True
    notes: str | None = None


class IncomeSourceCreate(InputModel):
    name: Name
    kind: IncomeKind
    account: AccountName
    expected_amount: NonNegativePaise
    cadence: IncomeCadence = IncomeCadence.monthly
    allocation_policy: AllocationPolicy = AllocationPolicy.allocated
    is_active: bool = True
    notes: str | None = None


class ExpenseCategoryCreate(InputModel):
    name: Name
    kind: CategoryKind
    is_amortized: bool = False
    is_active: bool = True


class ReserveCreate(InputModel):
    """Savings from before the first recorded month."""

    amount: PositivePaise
    date: date
    note: str | None = None


class SubscriptionCreate(InputModel):
    name: Name
    provider: Name | None = None
    category: Name | None = None
    investment: AccountName | None = None
    account: AccountName
    amount: NonNegativePaise
    billing_interval_count: int = Field(default=1, gt=0)
    billing_interval_unit: BillingIntervalUnit = BillingIntervalUnit.month
    coverage_months: Decimal = Field(gt=0, max_digits=5, decimal_places=2)
    anchor_date: date
    payment_mode: PaymentMode
    auto_renew: bool = True
    status: SubscriptionStatus = SubscriptionStatus.active
    trial_end_date: date | None = None
    grace_days: int = Field(default=0, ge=0)
    lapse_impact: LapseImpact = LapseImpact.none
    reminder_days_before: int = Field(default=3, ge=0)
    utilization: int | None = Field(default=None, ge=1, le=5)
    notes: str | None = None

    @model_validator(mode="after")
    def names_one_purpose(self) -> Self:
        """It costs money in a category, or it is a SIP that moves money to an investment."""
        if bool(self.category) == bool(self.investment):
            raise ValueError(f"{self.name!r} needs either a category or an investment")
        if self.investment and self.investment == self.account:
            raise ValueError(f"{self.name!r} cannot take its money from the investment itself")
        return self


class GoalCreate(InputModel):
    name: Name
    kind: GoalKind
    target_amount: PositivePaise
    current_amount: NonNegativePaise = 0
    monthly_contribution: NonNegativePaise = 0
    target_date: date | None = None
    priority: int = 100
    is_active: bool = True
    notes: str | None = None


class SeedData(InputModel):
    accounts: list[AccountCreate] = []
    income_sources: list[IncomeSourceCreate] = []
    categories: list[ExpenseCategoryCreate] = []
    subscriptions: list[SubscriptionCreate] = []
    goals: list[GoalCreate] = []
    reserve: ReserveCreate | None = None

    @model_validator(mode="before")
    @classmethod
    def envelopes_are_gone(cls, data: object) -> object:
        if isinstance(data, dict) and "envelopes" in data:
            raise ValueError(
                "envelopes were replaced by one reserve. Remove them, and write what you have "
                "saved under [reserve] with an amount and a date"
            )
        return data

    @model_validator(mode="after")
    def names_are_unique(self) -> Self:
        _reject_duplicates("accounts", [item.name for item in self.accounts])
        _reject_duplicates("income_sources", [item.name for item in self.income_sources])
        _reject_duplicates("categories", [item.name for item in self.categories])
        _reject_duplicates("subscriptions", [item.name for item in self.subscriptions])
        _reject_duplicates("goals", [item.name for item in self.goals])
        return self

    @model_validator(mode="after")
    def references_are_defined(self) -> Self:
        accounts = {account.name for account in self.accounts}
        for item in [*self.income_sources, *self.subscriptions]:
            if item.account not in accounts:
                raise ValueError(f"{item.name!r} uses undefined account {item.account!r}")

        categories = {category.name for category in self.categories}
        investments = {a.name for a in self.accounts if a.type == AccountType.broker}
        for item in self.subscriptions:
            if item.category and item.category not in categories:
                raise ValueError(f"{item.name!r} uses undefined category {item.category!r}")
            if item.investment and item.investment not in investments:
                raise ValueError(f"{item.name!r} uses undefined investment {item.investment!r}")
        return self


def _reject_duplicates(section: str, names: list[str]) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise ValueError(f"duplicate name in {section}: {name!r}")
        seen.add(name)


class AllocationPlanLineCreate(InputModel):
    target_type: PlanTargetType
    target_id: int = Field(gt=0)
    amount: NonNegativePaise


class AllocationPlanCreate(InputModel):
    month: Month
    allocatable_income: NonNegativePaise
    reserve: NonNegativePaise = 0
    lines: list[AllocationPlanLineCreate]

    @model_validator(mode="after")
    def targets_are_unique(self) -> Self:
        targets = {(line.target_type, line.target_id) for line in self.lines}
        if len(targets) < len(self.lines):
            raise ValueError("each target can appear only once in a plan")
        return self

    @model_validator(mode="after")
    def lines_match_income(self) -> Self:
        gap = self.allocatable_income - self.reserve - sum(line.amount for line in self.lines)
        if gap > 0:
            raise ValueError(
                f"plan leaves {format_inr(gap)} unallocated. Add it to a line or to the reserve"
            )
        if gap < 0:
            raise ValueError(f"plan is over-allocated by {format_inr(-gap)}")
        return self


class PlanFileLine(InputModel):
    """One line of a plan file. It names exactly one category, goal or investment."""

    category: Name | None = None
    goal: Name | None = None
    investment: AccountName | None = None
    amount: NonNegativePaise

    @model_validator(mode="before")
    @classmethod
    def envelopes_are_gone(cls, data: object) -> object:
        if isinstance(data, dict) and "envelope" in data:
            raise ValueError(
                "envelopes were replaced by one reserve. Plan the amount for a category, or add it "
                "to a line above `lines`, such as: reserve: 2000"
            )
        return data

    @property
    def target(self) -> tuple[PlanTargetType, str]:
        return self._named_targets()[0]

    @model_validator(mode="after")
    def names_one_target(self) -> Self:
        if len(self._named_targets()) != 1:
            raise ValueError("name exactly one category, goal or investment")
        return self

    def _named_targets(self) -> list[tuple[PlanTargetType, str]]:
        names = {
            PlanTargetType.category: self.category,
            PlanTargetType.goal: self.goal,
            PlanTargetType.investment: self.investment,
        }
        return [(target_type, name) for target_type, name in names.items() if name]


class PlanFile(InputModel):
    month: Month
    reserve: NonNegativePaise = 0
    lines: list[PlanFileLine]


class TransactionCreate(InputModel):
    """One movement of money. What it names decides whether it is spent, received or moved."""

    amount: PositivePaise
    date: date
    category: Name | None = None
    income: Name | None = None
    to_account: AccountName | None = None
    account: AccountName | None = None
    note: str | None = None
    spread_months: int | None = Field(default=None, ge=2, le=120)
    tags: list[Tag] = []
    from_reserve: bool = False

    @model_validator(mode="after")
    def names_one_target(self) -> Self:
        targets = [self.category, self.income, self.to_account]
        if len([name for name in targets if name]) != 1:
            raise ValueError("give exactly one category, income source or target account")
        return self

    @model_validator(mode="after")
    def only_categories_are_spread(self) -> Self:
        if self.spread_months and not self.category:
            raise ValueError("only spending on a category can be spread over months")
        return self

    @model_validator(mode="after")
    def reserve_pays_whole_expenses(self) -> Self:
        if self.from_reserve and (not self.category or self.spread_months):
            raise ValueError("the reserve only pays for a whole expense on a category")
        return self


class TagList(InputModel):
    tags: list[Tag] = Field(min_length=1)
