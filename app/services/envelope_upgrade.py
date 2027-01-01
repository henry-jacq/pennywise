"""Turn data from before the reserve, when savings were kept in envelopes, into today's form.

Migration 0005 uses this on the database, and loading a file uses it on older files. Both must give
the same rows, or two devices could not combine their data. So never change what it does.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta

from app.core.money import format_inr
from app.core.months import month_bounds

type Row = dict[str, object]
type Tables = dict[str, list[Row]]


def move_envelopes_to_reserve(old: Tables) -> Tables:
    """What the envelopes held, and what was left to assign, becomes the reserve and its history."""
    plans = sorted(old["allocation_plans"], key=lambda plan: plan["month"])
    closed_plans = [plan for plan in plans if plan["status"] == "closed"]
    spending = sorted((t for t in old["transactions"] if t["envelope_id"]), key=_id)
    assignments = sorted(old.get("assignments", []), key=_id)
    planned: defaultdict[object, Counter[object]] = defaultdict(Counter)
    for line in old["plan_lines"]:
        if line["target_type"] == "envelope":
            planned[line["plan_id"]][line["target_id"]] += line["amount_paise"]

    held_at_first = Counter({e["id"]: e["current_balance_paise"] for e in old["envelopes"]})
    for plan in closed_plans:
        held_at_first.subtract(planned[plan["id"]])
    closed_months = {plan["month"] for plan in closed_plans}
    for transaction in spending:
        if str(transaction["txn_date"])[:7] in closed_months:
            held_at_first[transaction["envelope_id"]] += transaction["amount_paise"]
    for assignment in assignments:
        if assignment["envelope_id"]:
            held_at_first[assignment["envelope_id"]] -= assignment["amount_paise"]

    contributions = {c.get("assignment_id"): c for c in old["goal_contributions"]}
    gifts = {
        assignment["id"]: _gift_entry(assignment, contributions[assignment["id"]])
        for assignment in assignments
        if assignment["goal_id"]
    }
    names = {envelope["id"]: envelope["name"] for envelope in old["envelopes"]}
    entries = [
        *(_month_entry(plan, planned[plan["id"]].total()) for plan in closed_plans),
        *(_spending_entry(t, names[t["envelope_id"]]) for t in spending),
        *gifts.values(),
    ]
    if held_at_first.total():
        entries.insert(0, _opening_entry(old["envelopes"], held_at_first, entries))
    entries = [entry for entry in entries if entry["amount_paise"]]
    for number, entry in enumerate(entries, start=1):
        entry["id"] = number

    replaced = {"envelopes", "assignments"}
    return {name: rows for name, rows in old.items() if name not in replaced} | {
        "reserve_entries": entries,
        "allocation_plans": [
            _without(plan, "left_over_paise", "flexible_income_paise")
            | {"reserve_paise": planned[plan["id"]].total()}
            for plan in old["allocation_plans"]
        ],
        "plan_lines": [r for r in old["plan_lines"] if r["target_type"] != "envelope"],
        "transactions": [_without(t, "envelope_id") for t in old["transactions"]],
        "goal_contributions": [
            _without(c, "assignment_id")
            | {"reserve_entry_id": gifts.get(c.get("assignment_id"), {}).get("id")}
            for c in old["goal_contributions"]
        ],
    }


def _opening_entry(envelopes: list[Row], held: Counter[object], later: list[Row]) -> Row:
    """What the envelopes held before anything was recorded, so it comes before everything else."""
    parts = [f"{e['name']} {format_inr(held[e['id']])}" for e in envelopes if held[e["id"]]]
    first = min(envelopes, key=_id)
    days = [entry["entry_date"] for entry in later]
    return _entry(
        min(days, default=_day(first["created_at"])),
        held.total(),
        first,
        note=f"Held in your envelopes: {', '.join(parts)}",
    )


def _month_entry(plan: Row, for_envelopes: int) -> Row:
    left_over = plan.get("left_over_paise") or 0
    return _entry(
        month_bounds(plan["month"])[1] - timedelta(days=1),
        left_over + plan["flexible_income_paise"] + for_envelopes,
        plan,
        month=plan["month"],
    )


def _spending_entry(transaction: Row, envelope: object) -> Row:
    return _entry(
        _day(transaction["txn_date"]),
        -transaction["amount_paise"],
        transaction,
        transaction_id=transaction["id"],
        note=f"From the envelope {envelope}",
    )


def _gift_entry(assignment: Row, contribution: Row) -> Row:
    return _entry(
        _day(assignment["assigned_on"]),
        -assignment["amount_paise"],
        assignment,
        transaction_id=contribution["transaction_id"],
    )


def _entry(
    day: date,
    amount_paise: int,
    source: Row,
    month: object = None,
    transaction_id: object = None,
    note: str | None = None,
) -> Row:
    """`source` is the old row this comes from. Its times are kept."""
    return {
        "entry_date": day,
        "amount_paise": amount_paise,
        "month": month,
        "transaction_id": transaction_id,
        "note": note,
        "created_at": source["created_at"],
        "updated_at": source["updated_at"],
    }


def _id(row: Row) -> object:
    return row["id"]


def _day(value: object) -> date:
    """Files hold dates as text, the database as dates."""
    return value if type(value) is date else date.fromisoformat(str(value)[:10])


def _without(row: Row, *columns: str) -> Row:
    return {name: value for name, value in row.items() if name not in columns}
