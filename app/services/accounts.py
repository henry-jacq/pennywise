"""What each account holds, and what investments are worth."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, AccountType, Transaction, TxnDirection, Valuation


@dataclass
class Holding:
    """An investment. Without a recorded value it counts as worth what was put in."""

    account: Account
    put_in: int
    value: int
    valued_on: date | None

    @property
    def gain(self) -> int:
        return self.value - self.put_in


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


def balances(session: Session) -> dict[int, int]:
    """Opening balance plus every recorded transaction, by account id."""
    changes = account_changes(session.scalars(select(Transaction)))
    return {
        account.id: account.opening_balance_paise + changes[account.id]
        for account in session.scalars(select(Account))
    }


def correct_balance(session: Session, account: Account, balance_paise: int) -> None:
    """Move the opening balance, so the account holds this much today."""
    account.opening_balance_paise += balance_paise - balances(session)[account.id]


def holdings(session: Session) -> list[Holding]:
    """Every active broker account, with its latest value and the money moved since."""
    put_in = balances(session)
    transactions = list(session.scalars(select(Transaction)))
    query = select(Account).where(Account.type == AccountType.broker, Account.is_active)
    result = []
    for account in session.scalars(query.order_by(Account.name)):
        latest = _latest_valuation(session, account)
        if latest is None:
            result.append(Holding(account, put_in[account.id], put_in[account.id], None))
            continue
        later = [t for t in transactions if t.txn_date > latest.valued_on]
        value = latest.value_paise + account_changes(later)[account.id]
        result.append(Holding(account, put_in[account.id], value, latest.valued_on))
    return result


def record_value(session: Session, account: Account, value_paise: int, day: date) -> None:
    """Store what an investment was worth. The same day again replaces the value."""
    if account.type != AccountType.broker:
        raise ValueError(f"{account.name} is not an investment. Only broker accounts have a value")
    query = select(Valuation).where(
        Valuation.account_id == account.id, Valuation.valued_on == day
    )
    existing = session.scalars(query).one_or_none()
    if existing:
        existing.value_paise = value_paise
        return
    session.add(Valuation(account_id=account.id, valued_on=day, value_paise=value_paise))


def _latest_valuation(session: Session, account: Account) -> Valuation | None:
    query = (
        select(Valuation)
        .where(Valuation.account_id == account.id)
        .order_by(Valuation.valued_on.desc())
        .limit(1)
    )
    return session.scalars(query).one_or_none()
