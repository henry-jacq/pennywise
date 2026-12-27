"""The web page: the same numbers as the commands, on one page. It never changes data.

Start it with `pennywise web`. Streamlit runs this file again after every click.
"""

from datetime import date

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.money import format_inr
from app.core.months import month_of
from app.models import Account, Envelope, Goal, Subscription
from app.reports.text import (
    describe_gain,
    goal_eta,
    goal_percent,
    long_date,
    month_name,
    month_notes,
    month_sections,
    total_due,
    transaction_target,
)
from app.services.accounts import balances, holdings
from app.services.billing import add_months, next_open_cycle
from app.services.closing import summarise_month
from app.services.envelopes import spent_since_close
from app.services.goals import forecast
from app.services.insights import build_dashboard
from app.services.planning import find_plan
from app.services.subscriptions import RUNNING, synced_subscriptions
from app.services.tags import tag_totals
from app.services.transactions import transactions_in
from app.services.trends import month_totals, spending_by_category
from app.web.charts import category_chart, month_chart

MONTHS_BACK = 12

type Table = list[dict[str, str]]


def main() -> None:
    st.set_page_config(page_title="Pennywise", page_icon="₹", layout="wide")
    st.title("Pennywise")
    today = date.today()
    overview, month, subscriptions, goals, accounts = st.tabs(
        ["Overview", "Month", "Subscriptions", "Goals and envelopes", "Accounts"]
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
        with goals:
            show_goals(session, today)
        with accounts:
            show_accounts(session)


def show_overview(session: Session, subscriptions: list[Subscription], today: date) -> None:
    dashboard = build_dashboard(session, subscriptions, today)
    spent, left, due, assign = st.columns(4)
    if dashboard.spent is None or dashboard.planned is None:
        spent.metric("Spent this month", "No plan yet")
    else:
        spent.metric("Spent this month", format_inr(dashboard.spent))
        left.metric("Left of the plan", format_inr(dashboard.planned - dashboard.spent))
    due.metric("Payments due", format_inr(total_due(dashboard.alerts)))
    assign.metric("Money to assign", format_inr(dashboard.to_assign))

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
    st.caption("Spending from envelopes is not included.")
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
    month = st.selectbox("Month", months, format_func=month_name)

    st.subheader("Where the money went")
    rows = spending_by_category(session, subscriptions, month)
    if rows:
        st.altair_chart(category_chart(rows), width="stretch")
    else:
        st.write("Nothing was spent.")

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
                    | {"Note": "Overspent" if row.is_overspent else ""}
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
                "Type": transaction.direction.value,
                "Account": transaction.account.name,
                "Note": transaction.description or "",
                "Tags": ", ".join(transaction.tags or []),
            }
            for transaction in transactions_in(session, month)
        ],
        "Nothing was recorded.",
    )


def show_subscriptions(subscriptions: list[Subscription], today: date) -> None:
    running = [s for s in subscriptions if s.status in RUNNING]
    monthly = sum(subscription.monthly_accrual_paise(today) for subscription in running)
    st.metric("All subscriptions, per month", format_inr(monthly))
    rows: Table = []
    for subscription in sorted(running, key=lambda s: s.name):
        cycle = next_open_cycle(subscription)
        rows.append(
            {
                "Name": subscription.name,
                "Per month": format_inr(subscription.monthly_accrual_paise(today)),
                "Per year": format_inr(subscription.annual_cost_paise(today)),
                "Next payment": format_inr(cycle.expected_amount_paise) if cycle else "",
                "Due": long_date(cycle.due_date) if cycle else "",
                "Use": f"{subscription.utilization} of 5" if subscription.utilization else "",
            }
        )
    show_table(rows, "No subscriptions yet.")


def show_goals(session: Session, today: date) -> None:
    st.subheader("Goals")
    query = select(Goal).where(Goal.is_active).order_by(Goal.priority, Goal.name)
    for goal in session.scalars(query):
        saved, target = format_inr(goal.current_amount_paise), format_inr(goal.target_amount_paise)
        percent = goal_percent(goal)
        st.progress(
            min(percent, 100),
            text=f"**{goal.name}** {percent}%: {saved} of {target}, "
            f"{goal_eta(goal, forecast(goal, today))}",
        )

    st.subheader("Envelopes")
    spent = spent_since_close(session)
    envelopes = select(Envelope).where(Envelope.is_active).order_by(Envelope.name)
    show_table(
        [
            {
                "Name": envelope.name,
                "Balance": format_inr(envelope.current_balance_paise),
                "Spent since the last close": format_inr(spent[envelope.id]),
            }
            for envelope in session.scalars(envelopes)
        ],
        "No envelopes yet.",
    )


def show_accounts(session: Session) -> None:
    held = balances(session)
    query = select(Account).where(Account.is_active).order_by(Account.type, Account.name)
    accounts = list(session.scalars(query))
    st.metric("All accounts", format_inr(sum(held[account.id] for account in accounts)))
    show_table(
        [
            {
                "Account": account.name,
                "Type": account.type.value.replace("_", " "),
                "Balance": format_inr(held[account.id]),
            }
            for account in accounts
        ],
        "No accounts yet.",
    )

    st.subheader("Investments")
    show_table(
        [
            {
                "Investment": holding.account.name,
                "Put in": format_inr(holding.put_in),
                "Worth": format_inr(holding.value),
                "Gain": describe_gain(holding.put_in, holding.value),
                "Valued on": long_date(holding.valued_on) if holding.valued_on else "never",
            }
            for holding in holdings(session)
        ],
        "No accounts of the type broker yet.",
    )

    st.subheader("Tags")
    show_table(
        [
            {"Tag": total.name, "Spent": format_inr(total.spent), "Used": f"{total.count}x"}
            for total in tag_totals(session)
        ],
        "No tags yet.",
    )


def show_table(rows: Table, when_empty: str) -> None:
    if not rows:
        st.write(when_empty)
        return
    amounts = [name for name, value in rows[0].items() if "₹" in value]
    right = st.column_config.TextColumn(alignment="right")
    st.dataframe(
        rows,
        hide_index=True,
        width="stretch",
        height="content",
        column_config={name: right for name in amounts},
    )


if __name__ == "__main__":
    main()
