"""Record money moving, and link it to the subscription payment it settles."""

from collections.abc import Iterable
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import split_evenly
from app.core.months import month_bounds
from app.models import (
    Account,
    BillingCycle,
    CycleStatus,
    ExpenseCategory,
    GoalContribution,
    IncomeSource,
    Subscription,
    Transaction,
    TxnDirection,
)
from app.schemas import TransactionCreate
from app.services.billing import add_months, mark_paid, mark_unpaid, next_open_cycle
from app.services.goals import remove_contribution
from app.services.lookup import find_by_name
from app.services.savings import record_transfer
from app.services.subscriptions import only_paying_account

# How many days before its due date a payment is still recognised.
EARLY_DAYS = 10


def build_transaction(session: Session, entry: TransactionCreate) -> Transaction:
    """Look up the names in an entry. The caller adds the result to the session."""
    transaction = Transaction(
        txn_date=entry.date,
        amount_paise=entry.amount,
        description=entry.note,
        spread_months=entry.spread_months,
        tags=sorted(set(entry.tags)) or None,
    )
    if entry.income:
        source = find_by_name(session, IncomeSource, entry.income)
        transaction.direction = TxnDirection.inflow
        transaction.income_source_id = source.id
        account = find_by_name(session, Account, entry.account) if entry.account else source.account
        transaction.account_id = account.id
        return transaction

    account = (
        find_by_name(session, Account, entry.account)
        if entry.account
        else only_paying_account(session)
    )
    transaction.account_id = account.id
    if entry.to_account:
        transaction.direction = TxnDirection.transfer
        transaction.counter_account_id = find_by_name(session, Account, entry.to_account).id
        if transaction.counter_account_id == transaction.account_id:
            raise ValueError("a transfer needs two different accounts")
        return transaction

    transaction.direction = TxnDirection.outflow
    transaction.category_id = find_by_name(session, ExpenseCategory, entry.category).id
    return transaction


def likely_payments(
    subscriptions: Iterable[Subscription], transaction: Transaction
) -> list[BillingCycle]:
    """Cycles this payment may have been for. The user decides; nothing is assumed."""
    latest_due = transaction.txn_date + timedelta(days=EARLY_DAYS)
    matches = []
    for subscription in subscriptions:
        if not _has_same_purpose(subscription, transaction):
            continue
        matches += [c for c in subscription.cycles if _is_unrecorded(c, transaction)]
        open_cycle = next_open_cycle(subscription)
        if open_cycle and open_cycle.due_date <= latest_due:
            matches.append(open_cycle)
    return matches


def settle_cycle(cycle: BillingCycle, transaction: Transaction) -> None:
    """Link the transaction to the cycle, marking the cycle paid if it was still open."""
    if cycle.status == CycleStatus.upcoming:
        mark_paid(cycle, transaction.amount_paise, transaction.txn_date)
    transaction.subscription_id = cycle.subscription.id  # a new cycle has no subscription_id yet
    cycle.transaction = transaction


def pay_cycle(
    session: Session, cycle: BillingCycle, amount_paise: int, paid_on: date
) -> list[GoalContribution]:
    """Pay from the subscription's own account. Returns what an investment added to its goal."""
    if amount_paise == 0:  # a free period moves no money, so there is nothing to record
        mark_paid(cycle, amount_paise, paid_on)
        return []
    subscription = cycle.subscription
    transaction = Transaction(
        txn_date=paid_on,
        account_id=subscription.account_id,
        counter_account_id=subscription.investment_id,
        direction=TxnDirection.transfer if subscription.investment_id else TxnDirection.outflow,
        amount_paise=amount_paise,
        category_id=subscription.category_id,
    )
    settle_cycle(cycle, transaction)
    return record_transfer(session, transaction)


def spread_shares(transaction: Transaction) -> list[tuple[date, int]]:
    """The first day of each month an expense is for, with that month's share of it."""
    first_day = transaction.txn_date.replace(day=1)
    shares = split_evenly(transaction.amount_paise, transaction.spread_months or 1)
    return [(add_months(first_day, offset), share) for offset, share in enumerate(shares)]


def transactions_in(session: Session, month: str) -> list[Transaction]:
    start, end = month_bounds(month)
    query = (
        select(Transaction)
        .where(Transaction.txn_date >= start, Transaction.txn_date < end)
        .order_by(Transaction.txn_date, Transaction.id)
    )
    return list(session.scalars(query))


def delete_transaction(session: Session, transaction: Transaction) -> None:
    """Remove a transaction. The subscription payment it settled becomes unpaid again."""
    entry = transaction.reserve_entry
    if entry and transaction.direction == TxnDirection.transfer:
        raise ValueError(
            "this money came from the reserve. Take it back with: "
            f"pennywise reserve undo {entry.id}"
        )
    if entry:
        session.delete(entry)
    query = select(GoalContribution).where(GoalContribution.transaction_id == transaction.id)
    for contribution in session.scalars(query):
        remove_contribution(session, contribution)
    cycle = transaction.billing_cycle
    if cycle:
        mark_unpaid(cycle)
        cycle.transaction = None
    session.delete(transaction)


def _has_same_purpose(subscription: Subscription, transaction: Transaction) -> bool:
    if subscription.investment_id:
        return subscription.investment_id == transaction.counter_account_id
    return subscription.category_id == transaction.category_id


def _is_unrecorded(cycle: BillingCycle, transaction: Transaction) -> bool:
    """Already marked paid with the same date and amount, but without a transaction."""
    return (
        cycle.status == CycleStatus.paid
        and cycle.transaction_id is None
        and cycle.paid_on == transaction.txn_date
        and cycle.actual_amount_paise == transaction.amount_paise
    )
