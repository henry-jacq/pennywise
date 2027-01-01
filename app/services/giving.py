"""Give money from the reserve to a goal or an investment, and take it back."""

from datetime import date

from sqlalchemy.orm import Session

from app.models import Account, AccountType, Goal, ReserveEntry, Transaction, TxnDirection
from app.services.accounts import require_investment
from app.services.closing import require_open_month
from app.services.goals import contribute, remove_contribution
from app.services.reserve import take_from_reserve
from app.services.savings import record_transfer


def give(
    session: Session,
    amount_paise: int,
    target: Goal | Account,
    today: date,
    source: Account | None = None,
    note: str | None = None,
) -> ReserveEntry:
    """Money for an investment really moves, so `source` is the account it leaves."""
    entry = take_from_reserve(session, amount_paise, today, note)
    investment = target.account if isinstance(target, Goal) else target
    if investment is None:
        if source:
            raise ValueError("--account is only needed when the money goes to an investment")
        contribute(target, amount_paise, today).reserve_entry = entry
        return entry

    entry.transaction = _transfer(amount_paise, investment, today, source, note)
    for contribution in record_transfer(session, entry.transaction):
        contribution.reserve_entry = entry
    return entry


def take_back(session: Session, entry: ReserveEntry) -> None:
    """Undo `give`."""
    contribution, transfer = entry.contribution, entry.transaction
    if transfer and transfer.direction != TxnDirection.transfer:
        raise ValueError(f"this paid an expense. Delete it with: pennywise tx delete {transfer.id}")
    if not contribution and not transfer:
        raise ValueError("only money given to a goal or an investment can be taken back")
    if entry.amount_paise > 0:
        goal = contribution.goal.name
        raise ValueError(
            f"this came from {goal} when its target was lowered. "
            f'Give it back with: pennywise reserve give AMOUNT --goal "{goal}"'
        )
    require_open_month(session, entry.entry_date)

    if contribution:
        remove_contribution(session, contribution)
    session.delete(entry)
    if transfer:
        session.delete(transfer)


def _transfer(
    amount_paise: int, investment: Account, day: date, source: Account | None, note: str | None
) -> Transaction:
    require_investment(investment)
    if source is None:
        raise ValueError(
            f"the money moves to {investment.name}, so say which account it leaves: "
            '--account "YOUR BANK"'
        )
    if source.type == AccountType.broker:
        raise ValueError(f"{source.name} is an investment itself. Choose the account of your bank")
    return Transaction(
        txn_date=day,
        account_id=source.id,
        counter_account_id=investment.id,
        direction=TxnDirection.transfer,
        amount_paise=amount_paise,
        description=note or "From the reserve",
    )
