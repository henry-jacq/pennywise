"""The web page: the same numbers as the commands, on one page. It never changes data.

Start it with `pennywise web`. Streamlit runs this file again after every click.
"""

from datetime import date

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import OUT_OF_DATE, SessionLocal, needs_update
from app.core.money import format_inr
from app.core.months import month_of
from app.models import Account, Subscription, Transaction
from app.reports.text import (
    describe_reserve_entry,
    goal_eta,
    long_date,
    month_name,
    month_notes,
    month_sections,
    reserve_advice,
    total_due,
    transaction_target,
)
from app.services.accounts import Holding, ValueEdit
from app.services.billing import add_months, next_open_cycle
from app.services.closing import summarise_month
from app.services.insights import build_dashboard
from app.services.planning import find_plan
from app.services.reserve import reserve_history
from app.services.savings import Asset, goal_progress, purchase_goals, savings_overview
from app.services.subscriptions import RUNNING, synced_subscriptions
from app.services.tags import tag_totals
from app.services.transactions import transactions_in
from app.services.trends import (
    Change,
    account_value_changes,
    compare_month,
    end_of_last_month,
    goal_changes,
    month_totals,
    monthly_cost_change,
    reserve_by_day,
    reserve_change,
    savings_change,
    total_change,
)
from app.web.charts import category_chart, month_chart, reserve_chart
from app.web.parts import Table, describe, show_goal_bars, show_metric, show_table

MONTHS_BACK = 12
# What to say about a marked row, by the title of its section.
ROW_NOTES = {"Budget": "Overspent", "Savings": "Taken out"}


def main() -> None:
    st.set_page_config(page_title="Pennywise", page_icon="₹", layout="wide")
    st.title("Pennywise")
    if needs_update():
        st.error(f"{OUT_OF_DATE}, then reload this page.")
        return
    today = date.today()
    overview, month, subscriptions, savings, goals, accounts = st.tabs(
        ["Overview", "Month", "Subscriptions", "Savings and investments", "Goals", "Accounts"]
    )
    # Never committed, so looking at the page cannot change anything.
    with SessionLocal() as session:
        loaded = synced_subscriptions(session, today)
        with overview:
            show_overview(session, loaded, today)
        with month:
            show_month(session, loaded, today)
        with subscriptions:
            show_subscriptions(loaded, today)
        with savings:
            show_savings(session, today)
        with goals:
            show_goals(session, today)
        with accounts:
            show_accounts(session, today)


def show_overview(session: Session, subscriptions: list[Subscription], today: date) -> None:
    dashboard = build_dashboard(session, subscriptions, today)
    month = compare_month(session, subscriptions, dashboard.month, today)
    compared_with = compared_month(dashboard.month, today)
    received, spent, saved = st.columns(3)
    with received:
        show_metric("Received this month", month.received, compared_with)
    with spent:
        show_metric("Spent this month", month.spent, compared_with, more_is_good=False)
    with saved:
        change = savings_change(session, today)
        show_metric("Savings and investments", change, last_month_end(today))

    left, due, reserve = st.columns(3)
    if dashboard.spent is None or dashboard.planned is None:
        left.metric("Left of the plan", "No plan yet")
    else:
        left.metric("Left of the plan", format_inr(dashboard.planned - dashboard.spent))
    due.metric("Payments due", format_inr(total_due(dashboard.alerts)))
    with reserve:
        show_metric("Reserve", reserve_change(session, today), last_month_end(today))

    advice = reserve_advice(dashboard.savings)
    if advice:
        st.subheader("What to do next")
        st.write(advice.text)
        st.code(advice.command, language=None)

    st.subheader("Payments that need attention")
    show_table(
        [
            {
                "Payment": alert.subscription.name,
                "Amount": format_inr(alert.cycle.expected_amount_paise),
                "Due": long_date(alert.cycle.due_date),
                "State": "Overdue" if alert.cycle.due_date < today else "Coming up",
            }
            for alert in dashboard.alerts
        ],
        "Nothing needs attention.",
    )

    st.subheader("Received and spent")
    totals = month_totals(session, subscriptions, today, 6)
    st.altair_chart(month_chart(totals), width="stretch")
    st.caption("Expenses paid from the reserve are not included.")
    with st.expander("Show as a table"):
        show_table(
            [
                {
                    "Month": month_name(total.month),
                    "Received": format_inr(total.received),
                    "Spent": format_inr(total.spent),
                }
                for total in totals
            ],
            "",
        )

    st.subheader("Large payments ahead")
    show_table(
        [
            {
                "Payment": cycle.subscription.name,
                "Amount": format_inr(cycle.expected_amount_paise),
                "Due": long_date(cycle.due_date),
            }
            for cycle in dashboard.large_payments
        ],
        "None in the next months.",
    )


def show_month(session: Session, subscriptions: list[Subscription], today: date) -> None:
    months = [month_of(add_months(today, -offset)) for offset in range(MONTHS_BACK)]
    month = st.selectbox("Month", months, format_func=month_name, key="month")

    result = compare_month(session, subscriptions, month, today)
    compared_with = compared_month(month, today)
    received, spent, _ = st.columns(3)
    with received:
        show_metric("Received", result.received, compared_with)
    with spent:
        show_metric("Spent", result.spent, compared_with, more_is_good=False)

    st.subheader("Where the money went")
    rows = [(name, change.now) for name, change in result.by_category if change.now]
    if rows:
        st.altair_chart(category_chart(rows), width="stretch")
    else:
        st.write("Nothing was spent.")
    if result.spent.before is not None:
        st.caption(f"Changes are from {compared_with}.")
        show_table(
            [
                {
                    "Category": name,
                    "Spent": format_inr(change.now),
                    "Before": format_inr(change.before or 0),
                    "Change": describe(change),
                }
                for name, change in result.by_category
            ],
            "",
            more_is_good=False,
        )

    plan = find_plan(session, month)
    if plan is None:
        st.info("This month has no saved plan.")
    else:
        summary = summarise_month(session, plan, subscriptions)
        for note in month_notes(summary):
            st.write(note)
        for section in month_sections(summary):
            st.subheader(section.title)
            show_table(
                [
                    {"Name": row.name}
                    | dict(zip(section.columns, map(format_inr, row.amounts)))
                    | {"Note": ROW_NOTES[section.title] if row.is_overspent else ""}
                    for row in section.rows
                ],
                "",
            )

    st.subheader("Transactions")
    show_table(
        [
            {
                "Number": str(transaction.id),
                "Date": long_date(transaction.txn_date),
                "For": transaction_target(transaction),
                "Amount": format_inr(transaction.amount_paise),
                "Type": transaction_type(transaction),
                "Account": transaction.account.name,
                "Note": transaction.description or "",
                "Tags": ", ".join(transaction.tags or []),
            }
            for transaction in transactions_in(session, month)
        ],
        "Nothing was recorded.",
    )


def transaction_type(transaction: Transaction) -> str:
    """What the reserve paid for does not count as spending of the month, so it stands out."""
    return "from the reserve" if transaction.reserve_entry else transaction.direction.value


def show_subscriptions(subscriptions: list[Subscription], today: date) -> None:
    running = sorted((s for s in subscriptions if s.status in RUNNING), key=lambda s: s.name)
    show_costs([s for s in running if s.investment is None], today)
    show_regular_investments([s for s in running if s.investment], today)


def show_costs(subscriptions: list[Subscription], today: date) -> None:
    costs = {s.name: monthly_cost_change(s, today) for s in subscriptions}
    show_metric(
        "All subscriptions, per month",
        total_change(costs.values()),
        "the prices a month ago",
        more_is_good=False,
    )
    rows: Table = [
        {
            "Name": subscription.name,
            "Per month": format_inr(costs[subscription.name].now),
            "Change": describe(costs[subscription.name]),
            "Per year": format_inr(subscription.annual_cost_paise(today)),
            **next_payment(subscription),
            "Use": f"{subscription.utilization} of 5" if subscription.utilization else "",
        }
        for subscription in subscriptions
    ]
    show_table(rows, "No subscriptions yet.", more_is_good=False)


def show_regular_investments(subscriptions: list[Subscription], today: date) -> None:
    st.subheader("Regular investments (SIP)")
    st.caption("You keep this money, so it is not part of the cost above.")
    show_table(
        [
            {
                "Name": subscription.name,
                "Into": subscription.investment.name,
                "Per month": format_inr(subscription.monthly_accrual_paise(today)),
                **next_payment(subscription),
            }
            for subscription in subscriptions
        ],
        "No regular investments yet.",
    )


def next_payment(subscription: Subscription) -> dict[str, str]:
    cycle = next_open_cycle(subscription)
    return {
        "Next payment": format_inr(cycle.expected_amount_paise) if cycle else "",
        "Due": long_date(cycle.due_date) if cycle else "",
    }


def show_savings(session: Session, today: date) -> None:
    savings = savings_overview(session, today)
    change = savings_change(session, today)
    show_metric("All savings and investments", change, last_month_end(today))

    st.subheader("Reserve")
    show_reserve(session, today)

    st.subheader("Goals")
    st.caption("What you save up to buy has its own tab and is not in the total.")
    show_goal_bars(savings.set_aside, goal_changes(session, today), "No emergency fund yet.")

    st.subheader("Investments")
    show_table([asset_row(asset) for asset in savings.assets], "No investments yet.", "Last edit")
    edited = [a.holding for a in savings.assets if a.holding and a.holding.edits]
    if edited:
        show_edits(edited)


def show_reserve(session: Session, today: date) -> None:
    history = reserve_history(session)
    if not history:
        st.write("Nothing yet. Each month you close adds what it left over.")
        return
    show_metric("In the reserve", reserve_change(session, today), last_month_end(today))
    held = reserve_by_day(history, today)
    if len(held) > 1:  # one day is only a dot
        st.altair_chart(reserve_chart(held), width="stretch")
    show_table(
        [
            {
                "Date": long_date(step.entry.entry_date),
                "Change": describe(Change(step.balance, step.balance - step.entry.amount_paise)),
                "Held after": format_inr(step.balance),
                "Why": describe_reserve_entry(step.entry),
            }
            for step in reversed(history)
        ],
        "",
    )


def asset_row(asset: Asset) -> dict[str, str]:
    edits = asset.holding.edits if asset.holding else []
    last = edits[-1] if edits else None
    return {
        "Name": asset.name,
        "Value": format_inr(asset.value),
        "Last edit": describe(edit_change(last)) if last else "",
        "Edited on": long_date(last.day) if last else "",
        "Why": (last.note or "") if last else "",
        "Goal": describe_goal(asset),
    }


def describe_goal(asset: Asset) -> str:
    """The goal of an account has its own name. Without an account, the asset is the goal."""
    if asset.progress is None:
        return ""
    details = f"{asset.progress.percent}%, {goal_eta(asset.progress)}"
    return f"{asset.progress.goal.name}: {details}" if asset.holding else details


def show_edits(holdings: list[Holding]) -> None:
    st.subheader("Every edit of a value")
    holding = st.selectbox("Investment", holdings, format_func=lambda h: h.account.name)
    show_table(
        [
            {
                "Date": long_date(edit.day),
                "Value": format_inr(edit.value),
                "Change": describe(edit_change(edit)),
                "Why": edit.note or "",
            }
            for edit in reversed(holding.edits)
        ],
        "",
    )
    st.caption("Money you moved in or out in between is not part of a change.")


def show_goals(session: Session, today: date) -> None:
    goals = purchase_goals(goal_progress(session, today))
    show_goal_bars(goals, goal_changes(session, today), "No goals yet.")


def show_accounts(session: Session, today: date) -> None:
    changes = account_value_changes(session, today)
    query = select(Account).where(Account.is_active).order_by(Account.type, Account.name)
    accounts = list(session.scalars(query))
    total = total_change(changes[account.id] for account in accounts)
    show_metric("All accounts", total, last_month_end(today))
    show_table(
        [
            {
                "Account": account.name,
                "Type": account.type.value.replace("_", " "),
                "Value": format_inr(changes[account.id].now),
                "Change": describe(changes[account.id]),
            }
            for account in accounts
        ],
        "No accounts yet.",
    )

    st.subheader("Tags")
    show_table(
        [
            {"Tag": total.name, "Spent": format_inr(total.spent), "Used": f"{total.count}x"}
            for total in tag_totals(session)
        ],
        "No tags yet.",
    )


def edit_change(edit: ValueEdit) -> Change:
    return Change(edit.value, edit.before)


def compared_month(month: str, today: date) -> str:
    """What `compare_month` compares this month with."""
    before = month_name(month_of(end_of_last_month(date.fromisoformat(f"{month}-01"))))
    return f"the same days of {before}" if month == month_of(today) else f"all of {before}"


def last_month_end(today: date) -> str:
    return f"the end of {month_name(month_of(end_of_last_month(today)))}"


if __name__ == "__main__":
    main()
