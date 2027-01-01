"""Checks the savings overview against Postgres."""

import unittest
from datetime import date

from sqlalchemy import select

from app.models import Account, AccountType, Goal, GoalContribution, GoalKind, Transaction
from app.schemas import TransactionCreate
from app.services.accounts import record_value
from app.services.goals import contribute
from app.services.reserve import add_to_reserve
from app.services.savings import (
    goal_progress,
    link_goal,
    purchase_goals,
    record_transfer,
    savings_overview,
    unlink_goal,
)
from app.services.transactions import build_transaction, delete_transaction
from tests.database import DatabaseTestCase

JANUARY = date(2030, 1, 10)
FEBRUARY = date(2030, 2, 10)


class SavingsTestCase(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        self.fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=40_000)
        self.emergency = self.add_goal("Emergency", GoalKind.emergency_fund, saved=5_000)
        self.shares = self.add_goal("Shares", GoalKind.investment, saved=1_000)
        self.gold = self.add_goal("Gold", GoalKind.investment, saved=2_000)
        self.bicycle = self.add_goal("Bicycle", GoalKind.purchase, saved=3_000)
        self.shares.account = self.fund
        self.session.add_all([self.fund, self.emergency, self.shares, self.gold, self.bicycle])
        self.session.flush()

    def add_goal(self, name: str, kind: GoalKind, saved: int) -> Goal:
        return Goal(
            name=name, kind=kind, target_amount_paise=100_000, current_amount_paise=saved
        )


class SavingsTest(SavingsTestCase):
    def test_linked_goal_holds_what_its_account_is_worth(self):
        record_value(self.session, self.fund, 60_000, JANUARY, "Market went up")
        self.session.flush()

        percent = {p.goal.name: p.percent for p in goal_progress(self.session, JANUARY)}

        self.assertEqual(percent, {"Bicycle": 3, "Emergency": 5, "Gold": 2, "Shares": 60})

    def test_every_amount_is_counted_once(self):
        add_to_reserve(self.session, 900, JANUARY, None)

        savings = savings_overview(self.session, JANUARY)

        self.assertEqual(savings.reserve, 900)
        self.assertEqual([p.goal.name for p in savings.set_aside], ["Emergency"])
        self.assertEqual(
            [(asset.name, asset.value) for asset in savings.assets],
            [("Fund", 40_000), ("Gold", 2_000)],
        )
        self.assertEqual(savings.total, 47_900)

    def test_overdrawn_reserve_lowers_the_total(self):
        add_to_reserve(self.session, -900, JANUARY, None)

        self.assertEqual(savings_overview(self.session, JANUARY).total, 46_100)

    def test_emergency_fund_is_filled_first(self):
        def unfinished() -> str | None:
            fund = savings_overview(self.session, JANUARY).unfinished_fund
            return fund.goal.name if fund else None

        self.assertEqual(unfinished(), "Emergency")
        contribute(self.emergency, 95_000, JANUARY)
        self.assertIsNone(unfinished())
        self.emergency.is_active = False
        self.assertIsNone(unfinished())

    def test_purchases_are_kept_apart(self):
        purchases = purchase_goals(goal_progress(self.session, JANUARY))

        self.assertEqual([p.goal.name for p in purchases], ["Bicycle"])

    def test_earlier_day_leaves_out_what_came_later(self):
        contribute(self.emergency, 500, FEBRUARY)
        add_to_reserve(self.session, 900, FEBRUARY, None)
        record_value(self.session, self.fund, 60_000, FEBRUARY, "Market went up")
        self.session.flush()

        self.assertEqual(savings_overview(self.session, JANUARY).total, 47_000)
        self.assertEqual(savings_overview(self.session, FEBRUARY).total, 68_400)

    def test_unused_account_counts_only_while_a_goal_needs_it(self):
        self.fund.is_active = False
        self.session.flush()
        self.assertEqual(savings_overview(self.session, JANUARY).assets[0].name, "Fund")

        self.shares.is_active = False
        self.session.flush()
        self.assertEqual([a.name for a in savings_overview(self.session, JANUARY).assets], ["Gold"])


class LinkTestCase(SavingsTestCase):
    def setUp(self):
        super().setUp()
        self.metal = Account(name="Metal", type=AccountType.broker, opening_balance_paise=7_000)
        self.bank = Account(name="Bank", type=AccountType.bank)
        self.session.add_all([self.metal, self.bank])
        self.session.flush()


class LinkTest(LinkTestCase):
    def test_linking_keeps_earlier_entries(self):
        contribute(self.gold, 500, JANUARY)

        link_goal(self.session, self.gold, self.metal)
        self.session.flush()

        self.assertEqual([c.amount_paise for c in self.gold.contributions], [500])
        gold = next(p for p in goal_progress(self.session, JANUARY) if p.goal is self.gold)
        self.assertEqual(gold.saved, 7_000)

    def test_linking_the_same_account_again_changes_nothing(self):
        link_goal(self.session, self.shares, self.fund)

        self.assertIs(self.shares.account, self.fund)

    def test_unlinked_goal_keeps_the_value(self):
        unlink_goal(self.session, self.shares)
        self.session.flush()

        self.assertIsNone(self.shares.account_id)
        self.assertEqual(self.shares.current_amount_paise, 40_000)

    def test_unusable_links_are_refused(self):
        cases = [
            (self.bicycle, self.metal, "Bicycle is not an investment goal"),
            (self.gold, self.bank, "Bank is not an investment"),
            (self.gold, self.fund, "already linked to Shares"),
        ]
        for goal, account, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                link_goal(self.session, goal, account)
        with self.assertRaisesRegex(ValueError, "Gold is not linked"):
            unlink_goal(self.session, self.gold)

    def test_linked_goal_is_not_changed_by_hand(self):
        with self.assertRaisesRegex(ValueError, '--to "Fund" --account "YOUR BANK"'):
            contribute(self.shares, 500, JANUARY)
        with self.assertRaisesRegex(ValueError, '--to "YOUR BANK" --account "Fund"'):
            contribute(self.shares, -500, JANUARY)


class TransferTest(LinkTestCase):
    def move(self, amount: str, source: str, target: str) -> Transaction:
        entry = TransactionCreate(amount=amount, date=JANUARY, account=source, to_account=target)
        transfer = build_transaction(self.session, entry)
        record_transfer(self.session, transfer)
        self.session.flush()
        return transfer

    def entries(self) -> list[tuple[str, int]]:
        self.session.flush()
        found = self.session.scalars(select(GoalContribution).order_by(GoalContribution.id))
        return sorted((entry.goal.name, entry.amount_paise) for entry in found)

    def test_moved_money_counts_for_the_goal(self):
        self.move("10", "Bank", "Fund")
        transfer = self.move("4", "Fund", "Bank")

        self.assertEqual(self.entries(), [("Shares", -400), ("Shares", 1_000)])
        self.assertEqual(self.shares.contributions[-1].transaction, transfer)
        self.assertEqual(self.shares.contributions[-1].month, "2030-01")
        # The amount typed in before the link is not used, so it stays as it was.
        self.assertEqual(self.shares.current_amount_paise, 1_000)
        self.assertEqual(savings_overview(self.session, JANUARY).assets[0].value, 40_600)

    def test_between_two_linked_accounts_both_goals_change(self):
        link_goal(self.session, self.gold, self.metal)
        self.move("10", "Fund", "Metal")

        self.assertEqual(self.entries(), [("Gold", 1_000), ("Shares", -1_000)])

    def test_other_entries_do_not_count(self):
        self.move("10", "Bank", "Metal")
        spent = Transaction(
            txn_date=JANUARY, account_id=self.fund.id, direction="outflow", amount_paise=100
        )
        record_transfer(self.session, spent)

        self.assertEqual(self.entries(), [])
        self.assertIn(spent, self.session)

    def test_deleting_a_transfer_takes_its_entry_along(self):
        contribute(self.gold, 500, JANUARY)
        transfer = self.move("10", "Bank", "Fund")

        delete_transaction(self.session, transfer)

        self.assertEqual(self.entries(), [("Gold", 500)])
        self.assertEqual(savings_overview(self.session, JANUARY).assets[0].value, 40_000)

    def test_deleting_after_the_link_is_gone_corrects_the_goal(self):
        transfer = self.move("10", "Bank", "Fund")
        unlink_goal(self.session, self.shares)

        delete_transaction(self.session, transfer)

        self.assertEqual(self.shares.current_amount_paise, 40_000)


if __name__ == "__main__":
    unittest.main()
