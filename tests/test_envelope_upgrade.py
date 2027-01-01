"""Checks how savings from before the reserve existed become its history."""

import copy
import unittest
from datetime import date

from app.services.envelope_upgrade import Row, Tables, move_envelopes_to_reserve

CREATED = "2030-01-01T08:00:00Z"
TIMES = {"created_at": CREATED, "updated_at": CREATED}
REPAIRS, GIFTS = 1, 2


def envelope(number: int, name: str, balance: int) -> Row:
    return {"id": number, "name": name, "current_balance_paise": balance, **TIMES}


def plan(
    number: int, month: str, status: str, left_over: int | None = None, flexible: int = 0
) -> Row:
    return {
        "id": number,
        "month": month,
        "status": status,
        "left_over_paise": left_over,
        "flexible_income_paise": flexible,
        **TIMES,
    }


def line(number: int, plan_id: int, target_type: str, target_id: int, amount: int) -> Row:
    return {
        "id": number,
        "plan_id": plan_id,
        "target_type": target_type,
        "target_id": target_id,
        "amount_paise": amount,
    }


def expense(number: int, day: str, envelope_id: int | None, amount: int) -> Row:
    return {
        "id": number,
        "txn_date": day,
        "envelope_id": envelope_id,
        "amount_paise": amount,
        **TIMES,
    }


def gift(number: int, amount: int, goal: int | None = None, to_envelope: int | None = None) -> Row:
    return {
        "id": number,
        "assigned_on": "2030-02-03",
        "amount_paise": amount,
        "goal_id": goal,
        "envelope_id": to_envelope,
        **TIMES,
    }


def contribution(number: int, assignment: int | None, transfer: int | None = None) -> Row:
    return {
        "id": number,
        "goal_id": 1,
        "amount_paise": 100,
        "assignment_id": assignment,
        "transaction_id": transfer,
    }


def old_data(**tables: list[Row]) -> Tables:
    empty: Tables = {
        "envelopes": [],
        "assignments": [],
        "allocation_plans": [],
        "plan_lines": [],
        "transactions": [],
        "goal_contributions": [],
    }
    return empty | tables


def a_full_history() -> Tables:
    """At first the envelopes held 1,000 for repairs and 500 for gifts.

    January is closed. It planned 200 and 50 for them, 150 went to repairs, and 330 of the plan
    and 70 flexible income were left over. So repairs held 1,050 and gifts 550.
    In February 100 of that went to a goal, 60 to a goal kept in an account and 40 to gifts, which
    then held 590. February is still open: 30 was spent on gifts, but that is not subtracted yet.
    """
    return old_data(
        envelopes=[envelope(REPAIRS, "Repairs", 105_000), envelope(GIFTS, "Gifts", 59_000)],
        allocation_plans=[
            plan(2, "2030-02", "active"),
            plan(1, "2030-01", "closed", left_over=33_000, flexible=7_000),
        ],
        plan_lines=[
            line(1, 1, "envelope", REPAIRS, 20_000),
            line(2, 1, "envelope", GIFTS, 5_000),
            line(3, 1, "category", REPAIRS, 600_000),
            line(4, 2, "envelope", REPAIRS, 20_000),
        ],
        transactions=[
            expense(1, "2030-01-10", None, 600_000),
            expense(2, "2030-01-12", REPAIRS, 15_000),
            expense(3, "2030-02-05", GIFTS, 3_000),
            expense(4, "2030-02-03", None, 6_000),
        ],
        assignments=[
            gift(1, 10_000, goal=1),
            gift(2, 6_000, goal=2),
            gift(3, 4_000, to_envelope=GIFTS),
        ],
        goal_contributions=[
            contribution(1, assignment=None),
            contribution(2, assignment=1),
            contribution(3, assignment=2, transfer=4),
        ],
    )


def history(new: Tables) -> list[tuple[str, int]]:
    return [(str(entry["entry_date"]), entry["amount_paise"]) for entry in new["reserve_entries"]]


def total(new: Tables) -> int:
    return sum(entry["amount_paise"] for entry in new["reserve_entries"])


class FullHistoryTest(unittest.TestCase):
    def setUp(self):
        self.new = move_envelopes_to_reserve(a_full_history())

    def test_nothing_is_lost_or_counted_twice(self):
        # In the envelopes, still to assign (400 - 200), and what February has spent already.
        self.assertEqual(total(self.new), 105_000 + 59_000 + 20_000 - 3_000)

    def test_the_history_is_rebuilt(self):
        self.assertEqual(
            history(self.new),
            [
                ("2030-01-12", 100_000 + 50_000),
                ("2030-01-31", 33_000 + 7_000 + 25_000),
                ("2030-01-12", -15_000),
                ("2030-02-05", -3_000),
                ("2030-02-03", -10_000),
                ("2030-02-03", -6_000),
            ],
        )
        entries = self.new["reserve_entries"]
        self.assertEqual([entry["id"] for entry in entries], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            [entry["month"] for entry in entries], [None, "2030-01", None, None, None, None]
        )
        self.assertEqual(
            [entry["note"] for entry in entries],
            [
                "Held in your envelopes: Repairs ₹1,000.00, Gifts ₹500.00",
                None,
                "From the envelope Repairs",
                "From the envelope Gifts",
                None,
                None,
            ],
        )

    def test_entries_know_what_they_paid(self):
        entries = self.new["reserve_entries"]
        self.assertEqual(
            [entry["transaction_id"] for entry in entries], [None, None, 2, 3, None, 4]
        )
        self.assertEqual(
            [entry["reserve_entry_id"] for entry in self.new["goal_contributions"]], [None, 5, 6]
        )

    def test_plans_keep_what_they_had_for_envelopes(self):
        plans = {row["month"]: row["reserve_paise"] for row in self.new["allocation_plans"]}

        self.assertEqual(plans, {"2030-01": 25_000, "2030-02": 20_000})
        self.assertEqual([row["id"] for row in self.new["plan_lines"]], [3])

    def test_nothing_old_is_left(self):
        self.assertNotIn("envelopes", self.new)
        self.assertNotIn("assignments", self.new)
        columns = {name for rows in self.new.values() for row in rows for name in row}
        gone = {"envelope_id", "assignment_id", "left_over_paise", "flexible_income_paise"}
        self.assertEqual(columns & gone, set())

    def test_dates_of_the_database_give_the_same_rows(self):
        from_database = a_full_history()
        for transaction in from_database["transactions"]:
            transaction["txn_date"] = date.fromisoformat(transaction["txn_date"])
        for assignment in from_database["assignments"]:
            assignment["assigned_on"] = date.fromisoformat(assignment["assigned_on"])

        new = move_envelopes_to_reserve(from_database)

        self.assertEqual(new["reserve_entries"], self.new["reserve_entries"])

    def test_the_old_data_is_not_changed(self):
        old = a_full_history()
        before = copy.deepcopy(old)

        move_envelopes_to_reserve(old)

        self.assertEqual(old, before)


class SpecialCasesTest(unittest.TestCase):
    def test_envelopes_without_any_history(self):
        new = move_envelopes_to_reserve(
            old_data(envelopes=[envelope(2, "Gifts", 500), envelope(1, "Repairs", 1_500)])
        )

        self.assertEqual(history(new), [("2030-01-01", 2_000)])

    def test_overdrawn_envelopes_lower_the_reserve(self):
        cases = [
            ("one of two", [-3_000, 5_000], [("2030-01-01", 2_000)]),
            ("more than the other holds", [-3_000, 1_000], [("2030-01-01", -2_000)]),
            ("as much as the other holds", [-3_000, 3_000], []),
        ]
        for name, (repairs, gifts), expected in cases:
            with self.subTest(name):
                new = move_envelopes_to_reserve(
                    old_data(
                        envelopes=[
                            envelope(REPAIRS, "Repairs", repairs),
                            envelope(GIFTS, "Gifts", gifts),
                        ]
                    )
                )
                self.assertEqual(history(new), expected)

    def test_overdrawn_by_the_spending_of_a_closed_month(self):
        # It held 10, got 20 and paid 50, which left it 20 short.
        new = move_envelopes_to_reserve(
            old_data(
                envelopes=[envelope(REPAIRS, "Repairs", -2_000)],
                allocation_plans=[plan(1, "2030-01", "closed", left_over=0)],
                plan_lines=[line(1, 1, "envelope", REPAIRS, 2_000)],
                transactions=[expense(1, "2030-01-10", REPAIRS, 5_000)],
            )
        )

        self.assertEqual(
            history(new), [("2030-01-10", 1_000), ("2030-01-31", 2_000), ("2030-01-10", -5_000)]
        )
        self.assertEqual(total(new), -2_000)

    def test_files_from_before_assignments_existed(self):
        old = old_data(
            envelopes=[envelope(REPAIRS, "Repairs", 3_000)],
            allocation_plans=[plan(1, "2030-01", "closed", flexible=400)],
            goal_contributions=[contribution(1, assignment=None)],
        )
        del old["assignments"]
        del old["allocation_plans"][0]["left_over_paise"]
        del old["goal_contributions"][0]["assignment_id"]

        new = move_envelopes_to_reserve(old)

        self.assertEqual(history(new), [("2030-01-31", 3_000), ("2030-01-31", 400)])
        self.assertIsNone(new["goal_contributions"][0]["reserve_entry_id"])

    def test_without_envelopes_the_closed_months_still_count(self):
        new = move_envelopes_to_reserve(
            old_data(
                allocation_plans=[
                    plan(1, "2030-01", "closed", left_over=-900, flexible=100),
                    plan(2, "2030-02", "closed", left_over=0),
                    plan(3, "2030-03", "active"),
                ]
            )
        )

        self.assertEqual(history(new), [("2030-01-31", -800)])
        self.assertEqual([row["reserve_paise"] for row in new["allocation_plans"]], [0, 0, 0])

    def test_nothing_at_all(self):
        self.assertEqual(move_envelopes_to_reserve(old_data())["reserve_entries"], [])

    def test_other_tables_stay_as_they_are(self):
        accounts = [{"id": 1, "name": "Example Bank"}]

        self.assertEqual(
            move_envelopes_to_reserve(old_data(accounts=accounts))["accounts"], accounts
        )


if __name__ == "__main__":
    unittest.main()
