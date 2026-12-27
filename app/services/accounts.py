"""What each account holds, and what investments are worth."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, AccountType, Transaction, TxnDirection, Valuation


@dataclass
class ValueEdit:
    """A value typed in by hand. `before` includes money moved in or out until that day."""

    day: date
    before: int
    value: int
    note: str | None


@dataclass
class Holding:
    """An investment and every edit of its value, oldest first."""

    account: Account
    value: int
    edits: list[ValueEdit]


def account_changes(transactions: Iterable[Transaction]) -> Counter[int]:
    """What the transactions add to each account, by account id."""
    changes: Counter[int] = Counter()
    for transaction in transactions:
        if transaction.direction == TxnDirection.inflow:
            changes[transaction.account_id] += transaction.amount_paise
            continue
        changes[transaction.account_id] -= transaction.amount_paise
        if transaction.direction == TxnDirection.transfer:
            changes[transaction.counter_account_id] += transaction.amount_paise
    return changes


def balances(session: Session, day: date = date.max) -> dict[int, int]:
    """Opening balance plus every transaction up to the end of a day, by account id."""
    changes = account_changes(
        session.scalars(select(Transaction).where(Transaction.txn_date <= day))
    )
    return {
        account.id: account.opening_balance_paise + changes[account.id]
        for account in session.scalars(select(Account))
    }


def account_values(session: Session, day: date = date.max) -> dict[int, int]:
    """What each account is worth, by id: its balance, or the value of an investment."""
    values = {holding.account.id: holding.value for holding in holdings(session, day)}
    return balances(session, day) | values


def correct_balance(session: Session, account: Account, balance_paise: int) -> None:
    """Move the opening balance, so the account holds this much today."""
    if account.type == AccountType.broker:
        raise ValueError(
            f"{account.name} is an investment. Change its value and say why: "
            f'pennywise invest value "{account.name}" RUPEES'
        )
    account.opening_balance_paise += balance_paise - balances(session)[account.id]


def holdings(session: Session, day: date = date.max) -> list[Holding]:
    """Every broker account as it was at the end of a day, also those no longer in use."""
    transactions = list(session.scalars(select(Transaction).where(Transaction.txn_date <= day)))
    valuations = list(
        session.scalars(
            select(Valuation).where(Valuation.valued_on <= day).order_by(Valuation.valued_on)
        )
    )
    accounts = select(Account).where(Account.type == AccountType.broker).order_by(Account.name)
    return [
        _holding(account, [v for v in valuations if v.account_id == account.id], transactions)
        for account in session.scalars(accounts)
    ]


def find_holding(session: Session, account: Account) -> Holding:
    _require_investment(account)
    return next(h for h in holdings(session) if h.account.id == account.id)


def record_value(
    session: Session, account: Account, value_paise: int, day: date, note: str
) -> None:
    """Store what an investment is worth and why. The same day again replaces the value."""
    _require_investment(account)
    if not note.strip():
        raise ValueError("say why the value changed")
    query = select(Valuation).where(
        Valuation.account_id == account.id, Valuation.valued_on == day
    )
    valuation = session.scalars(query).one_or_none()
    if valuation is None:
        valuation = Valuation(account_id=account.id, valued_on=day)
        session.add(valuation)
    valuation.value_paise = value_paise
    valuation.note = note.strip()


def _require_investment(account: Account) -> None:
    if account.type != AccountType.broker:
        raise ValueError(f"{account.name} is not an investment. Only broker accounts have a value")


def _holding(
    account: Account, valuations: list[Valuation], transactions: list[Transaction]
) -> Holding:
    """Start with the money put in. Each edit sets a new value, and money moved later is added."""
    value = account.opening_balance_paise
    edits = []
    for valuation in valuations:
        earlier = [t for t in transactions if _was_before(t, valuation)]
        transactions = [t for t in transactions if not _was_before(t, valuation)]
        before = value + account_changes(earlier)[account.id]
        value = valuation.value_paise
        edits.append(ValueEdit(valuation.valued_on, before, value, valuation.note))
    return Holding(account, value + account_changes(transactions)[account.id], edits)


def _was_before(transaction: Transaction, valuation: Valuation) -> bool:
    """On the same day the order they were recorded in decides."""
    recorded = (transaction.txn_date, transaction.created_at)
    return recorded <= (valuation.valued_on, valuation.updated_at)
