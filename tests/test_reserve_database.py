"""Runs the reserve against Postgres: how closed months build it, and what is paid from it."""

import unittest
from collections.abc import Callable
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    BillingCycle,
    CycleStatus,
    Goal,
    GoalContribution,
    GoalKind,
    ReserveEntry,
    Subscription,
    Transaction,
)
from app.schemas import SubscriptionCreate, TransactionCreate
from app.services.accounts import find_holding, holdings, record_value
from app.services.billing import next_open_cycle
from app.services.closing import MonthSummary, close_month, finished_plan, summarise_month
from app.services.giving import give, take_back
from app.services.goals import change_target, contribute
from app.services.lookup import find_by_name
from app.services.planning import build_plan, find_plan, load_plan_file, save_plan
from app.services.reserve import (
    correct_reserve,
    pay_from_reserve,
    reserve_balance,
    reserve_history,
)
from app.services.savings import link_goal, record_transfer, savings_overview, unlink_goal
from app.services.seed import load_seed_file, seed
from app.services.subscriptions import synced_subscription
from app.services.transactions import build_transaction, delete_transaction, pay_cycle
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
START = date(2026, 1, 1)
JANUARY = date(2030, 1, 10)
TODAY = date(2030, 2, 3)
IN_MARCH = date(2030, 3, 1)


class ReserveTestCase(DatabaseTestCase):
    """The reserve starts with 2,000.

    January: 10,000 salary and 700 flexible. 6,000 is spent and 500 goes to a goal, so 4,200 is
    left over.
    """

    def setUp(self):
        super().setUp()
        data = load_seed_file(ROOT / "seed.example.toml")
        data.subscriptions = []
        seed(self.session, data)
        self.bank = find_by_name(self.session, Account, "Example Bank")
        self.fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=80_000)
        self.metal = Account(name="Metal", type=AccountType.broker, opening_balance_paise=30_000)
        self.emergency = find_by_name(self.session, Goal, "Rainy day fund")
        self.shares = self.add_goal("Shares", GoalKind.investment)
        self.bicycle = self.add_goal("Bicycle", GoalKind.purchase)
        self.shares.account = self.fund
        self.session.add_all([self.fund, self.metal, self.shares, self.bicycle])
        self.session.flush()

        self.add("10000", income="Example salary")
        self.add("700", income="Example side income")
        self.spend("6000")
        contribute(self.emergency, 50_000, JANUARY)

    def add_goal(self, name: str, kind: GoalKind) -> Goal:
        return Goal(name=name, kind=kind, target_amount_paise=900_000, current_amount_paise=60_000)

    def add(self, amount: str, day: date = JANUARY, **names: str) -> Transaction:
        entry = TransactionCreate(amount=amount, date=day, **names)
        transaction = build_transaction(self.session, entry)
        record_transfer(self.session, transaction)
        self.session.flush()
        return transaction

    def spend(self, amount: str, day: date = JANUARY, account: str = "Example Bank") -> Transaction:
        return self.add(amount, day, category="Household", account=account)

    def spend_reserve(
        self, amount: str, day: date = JANUARY, account: str = "Example Bank"
    ) -> Transaction:
        entry = TransactionCreate(
            amount=amount, date=day, category="Household", account=account, from_reserve=True
        )
        expense = build_transaction(self.session, entry)
        pay_from_reserve(self.session, expense)
        self.session.flush()
        return expense

    def give(self, amount: int, target: Goal | Account, **options: Account | str) -> ReserveEntry:
        entry = give(self.session, amount, target, TODAY, **options)
        self.session.flush()
        return entry

    def take_back(self, entry: ReserveEntry) -> None:
        take_back(self.session, entry)
        self.session.flush()
        self.session.expire_all()

    def save_plan(self, month: str) -> None:
        plan_file = load_plan_file(ROOT / "plan.example.yaml")
        plan_file.month = month
        save_plan(self.session, build_plan(self.session, plan_file))
        self.session.flush()

    def close(self, month: str = "2030-01") -> MonthSummary:
        self.save_plan(month)
        plan = finished_plan(self.session, month, IN_MARCH)
        summary = self.summarise(month)
        close_month(self.session, plan, summary)
        self.session.flush()
        return summary

    def summarise(self, month: str = "2030-01") -> MonthSummary:
        subscriptions = list(self.session.scalars(select(Subscription)))
        return summarise_month(self.session, find_plan(self.session, month), subscriptions)

    def held(self) -> int:
        return reserve_balance(self.session)

    def value(self, investment: Account) -> int:
        return find_holding(self.session, investment).value

    def transactions(self) -> list[Transaction]:
        return list(self.session.scalars(select(Transaction).order_by(Transaction.id)))


class CloseTest(ReserveTestCase):
    def test_a_close_adds_what_is_left_over(self):
        cases = [
            ("left over", "0.01", 419_999),
            ("nothing left", "4200", 0),
            ("more used than received", "5000", -80_000),
            ("more used than the reserve holds", "7000", -280_000),
        ]
        for name, spent, added in cases:
            with self.subTest(name):
                attempt = self.session.begin_nested()
                self.spend(spent)

                summary = self.close()

                self.assertEqual(summary.reserve_added, added)
                self.assertEqual(self.held(), 200_000 + added)
                self.assertEqual(self.summarise().reserve_added, added)
                attempt.rollback()

    def test_flexible_income_goes_to_the_reserve_too(self):
        self.add("300", income="Example side income")

        summary = self.close()

        self.assertEqual((summary.income_received, summary.flexible_received), (1_000_000, 100_000))
        self.assertEqual(self.held(), 200_000 + 420_000 + 30_000)

    def test_an_open_month_adds_nothing_yet(self):
        self.save_plan("2030-01")

        self.assertEqual(self.summarise().reserve_added, 420_000)
        self.assertEqual(self.held(), 200_000)

    def test_the_order_of_closing_does_not_matter(self):
        self.add("900", TODAY, income="Example side income")
        self.spend("100", TODAY)

        self.close("2030-02")
        self.close("2030-01")

        self.assertEqual(self.held(), 200_000 + 80_000 + 420_000)
        self.assertEqual(self.summarise("2030-02").reserve_added, 80_000)
        self.assertEqual(
            [step.entry.month for step in reserve_history(self.session)],
            [None, "2030-01", "2030-02"],
        )


class HistoryTest(ReserveTestCase):
    def test_every_step_shows_what_the_reserve_held(self):
        self.close()
        self.give(100_000, self.bicycle, note="For the summer")
        self.spend_reserve("250", TODAY)

        steps = [
            (step.entry.entry_date, step.entry.amount_paise, step.balance)
            for step in reserve_history(self.session)
        ]

        self.assertEqual(
            steps,
            [
                (START, 200_000, 200_000),
                (date(2030, 1, 31), 420_000, 620_000),
                (TODAY, -100_000, 520_000),
                (TODAY, -25_000, 495_000),
            ],
        )

    def test_an_earlier_day_leaves_out_what_came_later(self):
        self.close()
        cases = [
            (date(2025, 12, 31), 0),
            (START, 200_000),
            (date(2030, 1, 30), 200_000),
            (date(2030, 1, 31), 620_000),
        ]
        for day, held in cases:
            with self.subTest(day=day):
                self.assertEqual(reserve_balance(self.session, day), held)
                self.assertEqual(savings_overview(self.session, day).reserve, held)

    def test_empty_reserve_has_no_history(self):
        for entry in self.session.scalars(select(ReserveEntry)):
            self.session.delete(entry)

        self.assertEqual((self.held(), reserve_history(self.session)), (0, []))


class ExpenseTest(ReserveTestCase):
    def test_the_month_does_not_pay_for_it(self):
        self.save_plan("2030-01")
        before = self.summarise()

        self.spend_reserve("1500")

        after = self.summarise()
        self.assertEqual(after.categories, before.categories)
        self.assertEqual(after.reserve_added, before.reserve_added)
        self.assertEqual((before.reserve_spent, after.reserve_spent), (0, 150_000))
        self.assertEqual(self.held(), 200_000 - 150_000)

    def test_only_what_the_reserve_holds_can_be_spent(self):
        with self.assertRaisesRegex(ValueError, "holds ₹2,000.00, which is not enough"):
            self.spend_reserve("2000.01")

        self.spend_reserve("2000")
        self.assertEqual(self.held(), 0)

    def test_deleting_the_expense_gives_the_money_back(self):
        expense = self.spend_reserve("1500")

        delete_transaction(self.session, expense)
        self.session.flush()

        self.assertEqual(self.held(), 200_000)
        self.assertNotIn(expense, self.transactions())

    def test_money_of_an_investment_is_not_in_the_reserve(self):
        with self.assertRaisesRegex(ValueError, "Fund is an investment"):
            self.spend_reserve("100", account="Fund")


class GiveTest(ReserveTestCase):
    def test_a_goal_gets_money_without_moving_any(self):
        before = self.transactions()

        entry = self.give(150_000, self.bicycle)

        self.assertEqual(self.bicycle.current_amount_paise, 60_000 + 150_000)
        self.assertEqual(entry.contribution.goal, self.bicycle)
        self.assertEqual(self.transactions(), before)
        self.assertEqual(self.held(), 50_000)

    def test_an_investment_gets_a_transfer(self):
        entry = self.give(150_000, self.metal, source=self.bank, note="Trying gold")

        transfer = entry.transaction
        self.assertEqual((transfer.account, transfer.counter_account), (self.bank, self.metal))
        self.assertEqual((transfer.description, entry.note), ("Trying gold", "Trying gold"))
        self.assertIsNone(entry.contribution)
        self.assertEqual(self.value(self.metal), 30_000 + 150_000)
        self.assertEqual(self.held(), 50_000)

    def test_a_linked_goal_and_its_investment_are_the_same(self):
        for target in (self.shares, self.fund):
            with self.subTest(target.name):
                attempt = self.session.begin_nested()

                entry = self.give(150_000, target, source=self.bank)

                self.assertEqual(entry.contribution.goal, self.shares)
                self.assertEqual(entry.contribution.transaction, entry.transaction)
                self.assertEqual(self.value(self.fund), 80_000 + 150_000)
                # A linked goal holds what the account is worth, so this stays as it was.
                self.assertEqual(self.shares.current_amount_paise, 60_000)
                self.assertEqual(self.held(), 50_000)
                attempt.rollback()

    def test_no_month_pays_for_it(self):
        january = self.close()
        self.save_plan("2030-02")

        self.give(100_000, self.bicycle)
        self.give(100_000, self.shares, source=self.bank)
        self.give(100_000, self.metal, source=self.bank)

        self.assertEqual(self.summarise("2030-01"), january)
        february = self.summarise("2030-02")
        self.assertEqual(february.reserve_added, 0)
        self.assertEqual([(g.name, g.added) for g in february.goals], [("Rainy day fund", 0)])
        self.assertEqual(february.investments, [])
        self.close("2030-02")
        self.assertEqual(self.held(), 620_000 - 300_000)

    def test_wrong_options_are_refused(self):
        cases = [
            (200_001, self.bicycle, None, "holds ₹2,000.00, which is not enough"),
            (100, self.bicycle, self.bank, "only needed when the money goes to an investment"),
            (100, self.shares, None, "money moves to Fund, so say which account it leaves"),
            (100, self.metal, None, "money moves to Metal, so say which account it leaves"),
            (100, self.metal, self.fund, "Fund is an investment itself"),
            (100, self.metal, self.metal, "Metal is an investment itself"),
            (100, self.bank, self.bank, "Example Bank is not an investment"),
        ]
        for amount, target, source, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                attempt = self.session.begin_nested()
                try:
                    self.give(amount, target, source=source)
                finally:
                    attempt.rollback()
        self.assertEqual(self.held(), 200_000)


class TakeBackTest(ReserveTestCase):
    def test_everything_is_as_before(self):
        before = self.transactions()
        cases = [
            (self.bicycle, {}),
            (self.emergency, {}),
            (self.shares, {"source": self.bank}),
            (self.metal, {"source": self.bank}),
        ]
        for target, options in cases:
            with self.subTest(target.name):
                entry = self.give(150_000, target, **options)

                self.take_back(entry)

                self.assertEqual(self.held(), 200_000)
                self.assertEqual(self.bicycle.current_amount_paise, 60_000)
                self.assertEqual(self.emergency.current_amount_paise, 50_000)
                self.assertEqual((self.value(self.fund), self.value(self.metal)), (80_000, 30_000))
                self.assertEqual(self.transactions(), before)
                [contribution] = self.session.scalars(select(GoalContribution))
                self.assertEqual(contribution.goal, self.emergency)

    def test_linking_or_unlinking_does_not_matter(self):
        entry = self.give(150_000, self.shares, source=self.bank)
        unlink_goal(self.session, self.shares)
        self.take_back(entry)
        self.assertEqual(self.shares.current_amount_paise, 80_000)
        self.assertEqual(self.value(self.fund), 80_000)

        entry = self.give(150_000, self.shares)
        link_goal(self.session, self.shares, self.fund)
        self.take_back(entry)
        self.assertEqual(self.value(self.fund), 80_000)
        self.assertEqual(self.held(), 200_000)

    def test_money_a_goal_no_longer_has_stays_gone(self):
        entry = self.give(100_000, self.bicycle)
        contribute(self.bicycle, -100_000, TODAY)

        with self.assertRaisesRegex(ValueError, "no longer holds that much"):
            take_back(self.session, entry)

    def test_a_closed_month_stays_as_it_is(self):
        entries = [
            self.give(50_000, self.bicycle),
            self.give(50_000, self.metal, source=self.bank),
        ]
        self.close("2030-02")

        for entry in entries:
            with self.assertRaisesRegex(ValueError, "2030-02 is closed"):
                take_back(self.session, entry)

    def test_only_gifts_can_be_taken_back(self):
        self.close()
        expense = self.spend_reserve("100", TODAY)
        savings, month, paid = [step.entry for step in reserve_history(self.session)]

        for entry in (savings, month):
            with self.assertRaisesRegex(ValueError, "only money given"):
                take_back(self.session, entry)
        with self.assertRaisesRegex(ValueError, f"tx delete {expense.id}"):
            take_back(self.session, paid)

    def test_a_transfer_is_only_undone_together_with_its_gift(self):
        entry = self.give(100_000, self.metal, source=self.bank)

        with self.assertRaisesRegex(ValueError, f"pennywise reserve undo {entry.id}"):
            delete_transaction(self.session, entry.transaction)


class CorrectTest(ReserveTestCase):
    def test_the_difference_is_kept_with_its_reason(self):
        for held, difference in ((500_000, 300_000), (0, -500_000)):
            with self.subTest(held=held):
                correct_reserve(self.session, held, TODAY, " Counted again ")

                self.assertEqual(self.held(), held)
                entry = reserve_history(self.session)[-1].entry
                self.assertEqual((entry.amount_paise, entry.note), (difference, "Counted again"))

    def test_a_correction_needs_a_reason_and_a_difference(self):
        with self.assertRaisesRegex(ValueError, "say why"):
            correct_reserve(self.session, 100, TODAY, " ")
        with self.assertRaisesRegex(ValueError, "already holds ₹2,000.00"):
            correct_reserve(self.session, 200_000, TODAY, "Counted again")
        self.assertEqual(self.held(), 200_000)


class EmergencyFundTest(ReserveTestCase):
    """The fund holds 500 since January."""

    def test_an_emergency_it_pays_leaves_the_month_as_it_was(self):
        self.save_plan("2030-02")

        contribute(self.emergency, -30_000, TODAY)
        self.spend("300", TODAY)

        february = self.summarise("2030-02")
        self.assertEqual(self.emergency.current_amount_paise, 20_000)
        self.assertEqual([goal.added for goal in february.goals], [-30_000])
        self.assertEqual(february.reserve_added, 0)
        self.assertEqual(self.held(), 200_000)

    def test_what_is_above_a_lower_target_goes_to_the_reserve(self):
        change_target(self.session, self.emergency, 20_000, TODAY, " Fewer bills ")
        self.session.flush()

        self.assertEqual(self.emergency.target_amount_paise, 20_000)
        self.assertEqual(self.emergency.current_amount_paise, 20_000)
        entry = reserve_history(self.session)[-1].entry
        self.assertEqual((entry.amount_paise, entry.note), (30_000, "Fewer bills"))
        self.assertEqual(entry.contribution.amount_paise, -30_000)

    def test_what_it_did_not_need_is_given_back_not_undone(self):
        change_target(self.session, self.emergency, 20_000, TODAY, "Fewer bills")
        entry = reserve_history(self.session)[-1].entry

        with self.assertRaisesRegex(ValueError, 'reserve give AMOUNT --goal "Rainy day fund"'):
            take_back(self.session, entry)
        self.assertEqual(self.emergency.current_amount_paise, 20_000)

    def test_the_month_does_not_count_it(self):
        self.save_plan("2030-02")

        change_target(self.session, self.emergency, 20_000, TODAY, "Fewer bills")
        self.session.flush()

        february = self.summarise("2030-02")
        self.assertEqual(february.reserve_added, 0)
        self.assertEqual([goal.added for goal in february.goals], [0])

    def test_a_target_below_what_it_holds_needs_a_reason(self):
        for note in (None, " "):
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "--note"):
                change_target(self.session, self.emergency, 49_999, TODAY, note)
        self.assertEqual(self.emergency.current_amount_paise, 50_000)
        self.assertEqual(self.held(), 200_000)

    def test_nothing_moves_while_the_target_is_not_below_what_it_holds(self):
        for target in (50_000, 2_000_000):
            with self.subTest(target=target):
                change_target(self.session, self.emergency, target, TODAY, None)

                self.assertEqual(self.emergency.target_amount_paise, target)
                self.assertEqual(self.emergency.current_amount_paise, 50_000)
        self.assertEqual(self.held(), 200_000)

    def test_other_goals_keep_what_they_have(self):
        change_target(self.session, self.bicycle, 10_000, TODAY, None)

        self.assertEqual(self.bicycle.target_amount_paise, 10_000)
        self.assertEqual(self.bicycle.current_amount_paise, 60_000)
        self.assertEqual(self.held(), 200_000)


class RegularInvestmentTest(ReserveTestCase):
    """A subscription that moves 1,000 a month to an investment."""

    def start(self, investment: Account) -> BillingCycle:
        sip = SubscriptionCreate(
            name="Monthly plan",
            investment=investment.name,
            account="Example Bank",
            amount=1000,
            coverage_months=1,
            anchor_date=date(2029, 12, 20),
            payment_mode="auto_debit",
        )
        data = load_seed_file(ROOT / "seed.example.toml")
        data.subscriptions = [sip]
        seed(self.session, data)
        return next_open_cycle(synced_subscription(self.session, "Monthly plan", JANUARY))

    def pay(self, investment: Account) -> tuple[BillingCycle, list[GoalContribution]]:
        cycle = self.start(investment)
        contributions = pay_cycle(self.session, cycle, 100_000, date(2030, 1, 20))
        self.session.flush()
        return cycle, contributions

    def test_a_payment_moves_money_and_costs_nothing(self):
        cycle, contributions = self.pay(self.metal)
        self.save_plan("2030-01")

        self.assertEqual(contributions, [])
        payment = cycle.transaction
        self.assertEqual((payment.account, payment.counter_account), (self.bank, self.metal))
        self.assertEqual(self.value(self.metal), 30_000 + 100_000)
        january = self.summarise()
        self.assertEqual(
            [(c.name, c.actual) for c in january.categories if c.actual], [("Household", 600_000)]
        )
        self.assertEqual(january.accruals, [])
        self.assertEqual([(i.name, i.added) for i in january.investments], [("Metal", 100_000)])
        self.assertEqual(january.reserve_added, 420_000 - 100_000)

    def test_a_payment_counts_for_a_linked_goal_only_once(self):
        _, [contribution] = self.pay(self.fund)
        self.save_plan("2030-01")

        self.assertEqual((contribution.goal, contribution.amount_paise), (self.shares, 100_000))
        january = self.summarise()
        self.assertEqual(
            [(goal.name, goal.added) for goal in january.goals],
            [("Rainy day fund", 50_000), ("Shares", 100_000)],
        )
        self.assertEqual(january.investments, [])
        self.assertEqual(january.reserve_added, 420_000 - 100_000)

    def test_deleting_the_payment_undoes_all_of_it(self):
        cycle, _ = self.pay(self.fund)
        self.save_plan("2030-01")

        delete_transaction(self.session, cycle.transaction)
        self.session.flush()
        self.session.expire_all()

        self.assertEqual((cycle.status, cycle.transaction), (CycleStatus.upcoming, None))
        self.assertEqual(self.value(self.fund), 80_000)
        self.assertEqual(self.shares.contributions, [])
        self.assertEqual(self.summarise().reserve_added, 420_000)

    def test_a_free_period_moves_nothing(self):
        cycle = self.start(self.metal)

        self.assertEqual(pay_cycle(self.session, cycle, 0, JANUARY), [])

        self.assertEqual(cycle.status, CycleStatus.paid)
        self.assertEqual(self.value(self.metal), 30_000)


class EveryRupeeOnceTest(ReserveTestCase):
    """After a close, all that was received is spent, or in the reserve, a goal or an investment."""

    def total(self) -> int:
        goals = self.session.scalars(select(Goal).where(Goal.account_id.is_(None)))
        return (
            self.held()
            + sum(goal.current_amount_paise for goal in goals)
            + sum(holding.value for holding in holdings(self.session))
        )

    def total_after(self, change: Callable[[], object]) -> int:
        attempt = self.session.begin_nested()
        change()
        self.session.flush()
        self.close()
        total = self.total()
        attempt.rollback()
        self.session.expire_all()
        return total

    def move(self, source: str, target: str) -> Transaction:
        return self.add("100", account=source, to_account=target)

    def test_only_income_and_spending_change_the_total(self):
        def buy_and_undo() -> None:
            delete_transaction(self.session, self.move("Example Bank", "Fund"))

        def sell_after_a_gain() -> None:
            record_value(self.session, self.metal, 30_000, date(2030, 1, 5), "Counted")
            self.move("Metal", "Example Bank")

        def give_and_spend() -> None:
            self.give(10_000, self.bicycle)
            contribute(self.bicycle, -10_000, JANUARY)
            self.spend("100")

        cases: list[tuple[str, Callable[[], object], int]] = [
            ("nothing", lambda: None, 0),
            ("buy", lambda: self.move("Example Bank", "Metal"), 0),
            ("buy for a goal", lambda: self.move("Example Bank", "Fund"), 0),
            ("sell", lambda: self.move("Metal", "Example Bank"), 0),
            ("sell from a goal", lambda: self.move("Fund", "Example Bank"), 0),
            ("sell after an edit", sell_after_a_gain, 0),
            ("move into a goal", lambda: self.move("Metal", "Fund"), 0),
            ("move out of a goal", lambda: self.move("Fund", "Metal"), 0),
            ("buy and undo", buy_and_undo, 0),
            ("save by hand", lambda: contribute(self.bicycle, 10_000, JANUARY), 0),
            ("take out by hand", lambda: contribute(self.bicycle, -10_000, JANUARY), 0),
            ("give to a goal", lambda: self.give(10_000, self.bicycle), 0),
            ("give to an investment", lambda: self.give(10_000, self.fund, source=self.bank), 0),
            ("give, then buy the thing", give_and_spend, -10_000),
            ("spend", lambda: self.spend("100"), -10_000),
            ("spend from the reserve", lambda: self.spend_reserve("100"), -10_000),
            ("fee of an investment", lambda: self.spend("100", account="Metal"), -10_000),
            ("fee of a goal", lambda: self.spend("100", account="Fund"), -10_000),
            (
                "income of an investment",
                lambda: self.add("100", income="Example side income", account="Metal"),
                10_000,
            ),
            (
                "income of a goal",
                lambda: self.add("100", income="Example side income", account="Fund"),
                10_000,
            ),
        ]
        before = self.total() - 50_000  # saved by hand from January's income
        for name, change, difference in cases:
            with self.subTest(name):
                self.assertEqual(
                    self.total_after(change), before + 1_070_000 - 600_000 + difference
                )


if __name__ == "__main__":
    unittest.main()
