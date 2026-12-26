"""Load starting data from a TOML file into the database."""

import tomllib
from pathlib import Path
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.models import (
    Account,
    Envelope,
    ExpenseCategory,
    Goal,
    IncomeSource,
    PriceChangeReason,
    Subscription,
    SubscriptionPrice,
)
from app.schemas import (
    AccountCreate,
    EnvelopeCreate,
    ExpenseCategoryCreate,
    GoalCreate,
    IncomeSourceCreate,
    SeedData,
    SubscriptionCreate,
)


def load_seed_file(path: Path) -> SeedData:
    with path.open("rb") as file:
        return SeedData.model_validate(tomllib.load(file))


def seed(session: Session, data: SeedData) -> int:
    """Add rows whose name is new and return how many. The caller commits."""
    added = _add_accounts(session, data.accounts)
    added += _add_categories(session, data.categories)
    session.flush()  # the lookups below must see the new rows

    accounts = {account.name: account for account in session.scalars(select(Account))}
    categories = {
        category.name: category for category in session.scalars(select(ExpenseCategory))
    }
    added += _add_income_sources(session, data.income_sources, accounts)
    added += _add_envelopes(session, data.envelopes, categories)
    added += _add_subscriptions(session, data.subscriptions, accounts, categories)
    added += _add_goals(session, data.goals)
    session.flush()
    return added


class Named(Protocol):
    name: str


def _only_new[Item: Named](
    session: Session, name_column: InstrumentedAttribute[str], items: list[Item]
) -> list[Item]:
    existing = set(session.scalars(select(name_column)))
    return [item for item in items if item.name not in existing]


def _add_accounts(session: Session, items: list[AccountCreate]) -> int:
    new = [
        Account(
            name=item.name,
            type=item.type,
            opening_balance_paise=item.opening_balance,
            is_active=item.is_active,
            notes=item.notes,
        )
        for item in _only_new(session, Account.name, items)
    ]
    session.add_all(new)
    return len(new)


def _add_categories(session: Session, items: list[ExpenseCategoryCreate]) -> int:
    new = [
        ExpenseCategory(
            name=item.name,
            kind=item.kind,
            is_amortized=item.is_amortized,
            is_active=item.is_active,
        )
        for item in _only_new(session, ExpenseCategory.name, items)
    ]
    session.add_all(new)
    return len(new)


def _add_income_sources(
    session: Session, items: list[IncomeSourceCreate], accounts: dict[str, Account]
) -> int:
    new = [
        IncomeSource(
            name=item.name,
            kind=item.kind,
            account=accounts[item.account],
            expected_amount_paise=item.expected_amount,
            cadence=item.cadence,
            allocation_policy=item.allocation_policy,
            is_active=item.is_active,
            notes=item.notes,
        )
        for item in _only_new(session, IncomeSource.name, items)
    ]
    session.add_all(new)
    return len(new)


def _add_envelopes(
    session: Session, items: list[EnvelopeCreate], categories: dict[str, ExpenseCategory]
) -> int:
    new = [
        Envelope(
            name=item.name,
            category=categories[item.category],
            monthly_contribution_paise=item.monthly_contribution,
            target_balance_paise=item.target_balance,
            current_balance_paise=item.current_balance,
            allow_negative=item.allow_negative,
            is_active=item.is_active,
            notes=item.notes,
        )
        for item in _only_new(session, Envelope.name, items)
    ]
    session.add_all(new)
    return len(new)


def _add_subscriptions(
    session: Session,
    items: list[SubscriptionCreate],
    accounts: dict[str, Account],
    categories: dict[str, ExpenseCategory],
) -> int:
    new = [
        Subscription(
            name=item.name,
            provider=item.provider,
            category=categories[item.category],
            account=accounts[item.account],
            billing_interval_count=item.billing_interval_count,
            billing_interval_unit=item.billing_interval_unit,
            coverage_months=item.coverage_months,
            anchor_date=item.anchor_date,
            payment_mode=item.payment_mode,
            auto_renew=item.auto_renew,
            status=item.status,
            trial_end_date=item.trial_end_date,
            grace_days=item.grace_days,
            lapse_impact=item.lapse_impact,
            reminder_days_before=item.reminder_days_before,
            utilization=item.utilization,
            notes=item.notes,
            prices=[
                SubscriptionPrice(
                    amount_paise=item.amount,
                    effective_from=item.anchor_date,
                    reason=PriceChangeReason.initial,
                )
            ],
        )
        for item in _only_new(session, Subscription.name, items)
    ]
    session.add_all(new)
    return len(new)


def _add_goals(session: Session, items: list[GoalCreate]) -> int:
    new = [
        Goal(
            name=item.name,
            kind=item.kind,
            target_amount_paise=item.target_amount,
            current_amount_paise=item.current_amount,
            monthly_contribution_paise=item.monthly_contribution,
            target_date=item.target_date,
            priority=item.priority,
            is_active=item.is_active,
            notes=item.notes,
        )
        for item in _only_new(session, Goal.name, items)
    ]
    session.add_all(new)
    return len(new)
