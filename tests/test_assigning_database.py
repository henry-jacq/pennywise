"""Runs the assigning of left over money against Postgres."""

import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import Account, AccountType, Envelope, Goal, GoalKind, Subscription, Transaction
from app.schemas import TransactionCreate
from app.services.accounts import find_holding
from app.services.assigning import assign, money_to_assign, undo_assignment
from app.services.closing import close_month, finished_plan, summarise_month
from app.services.goals import contribute
from app.services.lookup import find_by_name
from app.services.planning import build_plan, find_plan, load_plan_file, save_plan
from app.services.savings import link_goal, record_transfer, unlink_goal
from app.services.seed import load_seed_file, seed
from app.services.transactions import build_transaction, delete_transaction
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
TODAY = date(2030, 2, 3)


class AssignTestCase(DatabaseTestCase):
    """January: 10,000 salary and 700 flexible. 6,000 spent, 200 to an envelope, 500 to a goal."""

    def setUp(self):
        super().setUp()
        data = load_seed_file(ROOT / "seed.example.toml")
        data.subscriptions = []
        seed(self.session, data)
        self.goal = find_by_name(self.session, Goal, "Rainy day fund")
        self.envelope = find_by_name(self.session, Envelope, "Repairs")
        self.add("10000", income="Example salary")
        self.add("700", income="Example side income")
        self.add("6000", category="Household", account="Example Bank")
        contribute(self.goal, 50_000, date(2030, 1, 10))

    def add(self, amount: str, day: date = date(2030, 1, 10), **names: str) -> None:
        entry = TransactionCreate(amount=amount, date=day, **names)
        self.session.add(build_transaction(self.session, entry))
        self.session.flush()

    def close(self, month: str, today: date) -> None:
        plan_file = load_plan_file(ROOT / "plan.example.yaml")
        plan_file.month = month
        save_plan(self.session, build_plan(self.session, plan_file))
        self.session.flush()
        plan = finished_plan(self.session, month, today)
        close_month(self.session, plan, self.summarise(month))
        self.session.flush()

    def summarise(self, month: str):
        subscriptions = list(self.session.scalars(select(Subscription)))
        return summarise_month(self.session, find_plan(self.session, month), subscriptions)


class AssignTest(AssignTestCase):
    def test_a_close_adds_what_was_not_used(self):
        self.assertEqual(money_to_assign(self.session), 0)

        self.close("2030-01", TODAY)

        self.assertEqual(self.summarise("2030-01").left_over, 330_000)
        self.assertEqual(money_to_assign(self.session), 330_000 + 70_000)

    def test_overspending_reduces_what_can_be_assigned(self):
        self.add("5000", category="Household", account="Example Bank")

        self.close("2030-01", TODAY)

        self.assertEqual(money_to_assign(self.session), -170_000 + 70_000)
        with self.assertRaisesRegex(ValueError, "nothing to assign"):
            assign(self.session, 1, self.goal, TODAY)

    def test_only_what_is_left_can_be_assigned(self):
        self.close("2030-01", TODAY)
        assign(self.session, 300_000, self.goal, TODAY)
        self.session.flush()

        self.assertEqual(self.goal.current_amount_paise, 350_000)
        with self.assertRaisesRegex(ValueError, "only ₹1,000.00 is left"):
            assign(self.session, 100_001, self.envelope, TODAY)
        assign(self.session, 100_000, self.envelope, TODAY)
        self.session.flush()
        self.assertEqual(self.envelope.current_balance_paise, 20_000 + 100_000)
        self.assertEqual(money_to_assign(self.session), 0)

    def test_closed_months_keep_their_numbers(self):
        self.close("2030-01", TODAY)
        before = self.summarise("2030-01")
        assign(self.session, 100_000, self.envelope, TODAY)
        assign(self.session, 100_000, self.goal, TODAY)
        self.session.flush()

        after = self.summarise("2030-01")
        self.assertEqual([e.balance for e in after.envelopes], [20_000])
        self.assertEqual(after.goals, before.goals)

        # In February the money was already there, so it does not reduce what February leaves.
        self.close("2030-02", date(2030, 3, 1))
        february = self.summarise("2030-02")
        self.assertEqual([goal.added for goal in february.goals], [0])
        self.assertEqual(
            [(e.opening, e.balance) for e in february.envelopes], [(120_000, 140_000)]
        )
        self.assertEqual([e.balance for e in self.summarise("2030-01").envelopes], [20_000])

    def test_undo_puts_everything_back(self):
        self.close("2030-01", TODAY)
        for target in (self.goal, self.envelope):
            with self.subTest(target=target.name):
                assignment = assign(self.session, 100_000, target, TODAY)
                self.session.flush()
                undo_assignment(self.session, assignment)
                self.session.flush()
                self.assertEqual(money_to_assign(self.session), 400_000)
        self.session.refresh(self.goal)
        self.assertEqual(self.goal.current_amount_paise, 50_000)
        self.assertEqual(len(self.goal.contributions), 1)
        self.assertEqual(self.envelope.current_balance_paise, 20_000)

    def test_undo_is_refused_when_the_money_has_moved_on(self):
        self.close("2030-01", TODAY)
        assignment = assign(self.session, 100_000, self.goal, TODAY)
        contribute(self.goal, -120_000, TODAY)
        self.session.flush()

        with self.assertRaisesRegex(ValueError, "no longer holds that much"):
            undo_assignment(self.session, assignment)
        contribute(self.goal, 120_000, TODAY)
        self.close("2030-02", date(2030, 3, 1))
        with self.assertRaisesRegex(ValueError, "closed since"):
            undo_assignment(self.session, assignment)


class LinkedGoalTest(AssignTestCase):
    """The goal is kept in a broker account, so giving it money means moving money."""

    def setUp(self):
        super().setUp()
        self.fund = Account(name="Fund", type=AccountType.broker)
        self.bank = find_by_name(self.session, Account, "Example Bank")
        self.goal.kind = GoalKind.investment
        self.session.add(self.fund)
        link_goal(self.session, self.goal, self.fund)
        self.session.flush()

    def assign(self, amount: int):
        assignment = assign(self.session, amount, self.goal, TODAY, self.bank)
        self.session.flush()
        return assignment

    def fund_value(self) -> int:
        return find_holding(self.session, self.fund).value

    def test_a_transfer_counts_in_the_plan_of_its_month(self):
        entry = TransactionCreate(
            amount="300", date=date(2030, 1, 20), account="Example Bank", to_account="Fund"
        )
        record_transfer(self.session, build_transaction(self.session, entry))

        self.close("2030-01", TODAY)

        [goal] = self.summarise("2030-01").goals
        self.assertEqual(goal.added, 50_000 + 30_000)
        self.assertEqual(self.summarise("2030-01").left_over, 330_000 - 30_000)

    def test_assigned_money_moves_and_is_not_from_this_month(self):
        self.close("2030-01", TODAY)

        assignment = self.assign(100_000)

        self.assertEqual(self.fund_value(), 100_000)
        transfer = assignment.contribution.transaction
        self.assertEqual((transfer.account, transfer.counter_account), (self.bank, self.fund))
        self.assertEqual(money_to_assign(self.session), 300_000)
        self.close("2030-02", date(2030, 3, 1))
        self.assertEqual([g.added for g in self.summarise("2030-02").goals], [0])

    def test_undo_moves_the_money_back(self):
        self.close("2030-01", TODAY)
        before = len(self.session.scalars(select(Transaction)).all())

        undo_assignment(self.session, self.assign(100_000))
        self.session.flush()

        self.assertEqual(self.fund_value(), 0)
        self.assertEqual(len(self.session.scalars(select(Transaction)).all()), before)
        self.assertEqual(money_to_assign(self.session), 400_000)

    def test_undo_after_linking_or_unlinking(self):
        self.close("2030-01", TODAY)
        assignment = self.assign(100_000)
        unlink_goal(self.session, self.goal)
        undo_assignment(self.session, assignment)
        self.session.flush()
        self.assertEqual((self.goal.current_amount_paise, self.fund_value()), (0, 0))

        assignment = assign(self.session, 70_000, self.goal, TODAY)
        link_goal(self.session, self.goal, self.fund)
        self.session.flush()
        undo_assignment(self.session, assignment)
        self.session.flush()
        self.assertEqual(self.fund_value(), 0)
        self.assertEqual(money_to_assign(self.session), 400_000)

    def test_assigned_transfer_is_only_undone_as_a_whole(self):
        self.close("2030-01", TODAY)
        assignment = self.assign(100_000)

        with self.assertRaisesRegex(ValueError, f"assign --undo {assignment.id}"):
            delete_transaction(self.session, assignment.contribution.transaction)

    def test_source_is_needed_only_for_a_linked_goal(self):
        self.close("2030-01", TODAY)

        with self.assertRaisesRegex(ValueError, "is kept in Fund"):
            assign(self.session, 100, self.goal, TODAY)
        with self.assertRaisesRegex(ValueError, "two different accounts"):
            assign(self.session, 100, self.goal, TODAY, self.fund)
        self.goal.account = None
        for target in (self.goal, self.envelope):
            with self.subTest(target.name), self.assertRaisesRegex(ValueError, "only for a goal"):
                assign(self.session, 100, target, TODAY, self.bank)


if __name__ == "__main__":
    unittest.main()
