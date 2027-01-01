"""Runs the monthly close against Postgres."""

import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    Accrual,
    AllocationPlan,
    Goal,
    GoalKind,
    PlanStatus,
    ReserveEntry,
    Subscription,
)
from app.schemas import TransactionCreate
from app.services.billing import next_open_cycle, sync_cycles
from app.services.closing import (
    MonthSummary,
    category_spending,
    close_month,
    finished_plan,
    plan_to_close,
    require_open_month,
    require_open_months,
    summarise_month,
)
from app.services.goals import contribute
from app.services.insights import build_dashboard, large_payments, month_insights
from app.services.planning import build_plan, load_plan_file, save_plan
from app.services.reserve import pay_from_reserve, reserve_balance
from app.services.savings import link_goal, record_transfer, unlink_goal
from app.services.seed import load_seed_file, seed
from app.services.transactions import build_transaction, pay_cycle
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
MONTH = "2030-01"
MONTH_START = date(2030, 1, 1)
AFTER = date(2030, 2, 1)


class CloseMonthTest(DatabaseTestCase):
    """The example data starts its subscriptions on 1 January, here moved to 2030."""

    def setUp(self):
        super().setUp()
        seed_data = load_seed_file(ROOT / "seed.example.toml")
        for item in seed_data.subscriptions:
            item.anchor_date = MONTH_START
        seed(self.session, seed_data)
        self.subscriptions = list(self.session.scalars(select(Subscription)))
        self.sync(AFTER)
        self.plan_file = load_plan_file(ROOT / "plan.example.yaml")
        save_plan(self.session, build_plan(self.session, self.plan_file))

    def sync(self, today: date) -> None:
        for subscription in self.subscriptions:
            sync_cycles(subscription, today)

    def add(self, amount: str, day: date = date(2030, 1, 15), **names: str | int) -> None:
        entry = TransactionCreate(amount=amount, date=day, **names)
        self.session.add(build_transaction(self.session, entry))

    def spend(self, amount: str, day: date = date(2030, 1, 15), **names: str) -> None:
        self.add(amount, day, account="Example Bank", **names)

    def spend_reserve(self, amount: str, day: date = date(2030, 1, 15)) -> None:
        entry = TransactionCreate(
            amount=amount,
            date=day,
            category="Household",
            account="Example Bank",
            from_reserve=True,
        )
        pay_from_reserve(self.session, build_transaction(self.session, entry))

    def summarise(self) -> tuple[AllocationPlan, MonthSummary]:
        plan = plan_to_close(self.session, MONTH, AFTER)
        return plan, summarise_month(self.session, plan, self.subscriptions)

    def test_subscriptions_count_at_their_monthly_cost(self):
        self.spend("250", category="Household")
        self.spend("50", category="Entertainment")

        _, summary = self.summarise()
        actual = {result.name: result.actual for result in summary.categories}
        # Entertainment: 50 spent + 99.50 music + 100 for one month of the 1200 yearly magazine.
        self.assertEqual(actual, {"Household": 25_000, "Entertainment": 24_950})

    def test_only_this_month_counts(self):
        self.spend("1", day=date(2029, 12, 31), category="Household")
        self.spend("2", day=date(2030, 1, 31), category="Household")
        self.spend("4", day=AFTER, category="Household")

        _, summary = self.summarise()
        household = next(r for r in summary.categories if r.name == "Household")
        self.assertEqual(household.actual, 200)

    def test_goal_contributions_of_the_month_are_compared(self):
        goal = self.session.scalars(select(Goal)).one()
        contribute(goal, 30_000, date(2030, 1, 10))
        contribute(goal, -5_000, date(2030, 1, 20))
        contribute(goal, 40_000, AFTER)

        _, summary = self.summarise()
        (result,) = summary.goals
        self.assertEqual((result.planned, result.added), (50_000, 25_000))

    def test_flexible_income_is_kept_apart(self):
        self.add("10000", income="Example salary")
        self.add("700", income="Example side income")

        _, summary = self.summarise()
        self.assertEqual(summary.income_received, 1_000_000)
        self.assertEqual(summary.flexible_received, 70_000)

    def test_unpaid_payment_is_reported_and_costs_nothing(self):
        for subscription in self.subscriptions:
            subscription.anchor_date = date(2029, 12, 1)
            subscription.prices[0].effective_from = date(2029, 12, 1)
            subscription.cycles.clear()
        self.session.flush()
        self.sync(AFTER)

        _, summary = self.summarise()
        self.assertEqual(
            [(c.subscription.name, c.due_date) for c in summary.unpaid],
            [("Music streaming", MONTH_START)],
        )
        self.assertEqual([accrual.amount_paise for accrual in summary.accruals], [10_000])

    def test_closing_fills_the_reserve_and_locks_the_month(self):
        self.add("500", income="Example salary")
        plan, summary = self.summarise()
        self.assertEqual((summary.reserve_planned, summary.reserve_added), (20_000, 30_050))
        close_month(self.session, plan, summary)
        self.session.flush()

        entry = self.session.scalars(select(ReserveEntry).where(ReserveEntry.month == MONTH)).one()
        self.assertEqual((entry.entry_date, entry.amount_paise), (date(2030, 1, 31), 30_050))
        self.assertEqual(reserve_balance(self.session), 200_000 + 30_050)
        self.assertEqual(plan.status, PlanStatus.closed)
        accruals = self.session.scalars(select(Accrual)).all()
        self.assertEqual(sorted(a.amount_paise for a in accruals), [9_950, 10_000])

        for change in (
            lambda: plan_to_close(self.session, MONTH, AFTER),
            lambda: require_open_month(self.session, date(2030, 1, 31)),
            lambda: save_plan(self.session, build_plan(self.session, self.plan_file)),
        ):
            with self.assertRaisesRegex(ValueError, "2030-01 is closed"):
                change()
        require_open_month(self.session, AFTER)

    def test_spending_from_the_reserve_counts_at_once_and_only_once(self):
        self.spend_reserve("150")
        self.spend_reserve("20", day=AFTER)
        self.spend("5", category="Household")
        self.assertEqual(reserve_balance(self.session), 200_000 - 17_000)

        plan, summary = self.summarise()
        close_month(self.session, plan, summary)

        # 5 spent and 199.50 for the subscriptions, without any income.
        self.assertEqual((summary.reserve_spent, summary.reserve_added), (15_000, -20_450))
        self.assertEqual(reserve_balance(self.session), 200_000 - 17_000 - 20_450)

    def test_closed_month_keeps_its_final_numbers(self):
        self.spend_reserve("150")
        plan, before = self.summarise()
        close_month(self.session, plan, before)
        self.session.flush()

        # February is closed too, and an old payment is recorded, after January was finished.
        self.plan_file.month = "2030-02"
        save_plan(self.session, build_plan(self.session, self.plan_file))
        self.spend_reserve("30", day=date(2030, 2, 10))
        february = plan_to_close(self.session, "2030-02", date(2030, 3, 1))
        close_month(
            self.session, february, summarise_month(self.session, february, self.subscriptions)
        )
        for subscription in self.subscriptions:
            pay_cycle(self.session, next_open_cycle(subscription), 5_000, date(2030, 1, 31))
        self.session.flush()

        plan = finished_plan(self.session, MONTH, date(2030, 3, 1))
        after = summarise_month(self.session, plan, self.subscriptions)
        self.assertEqual(after.categories, before.categories)
        self.assertEqual((before.reserve_spent, before.reserve_added), (15_000, -19_950))
        self.assertEqual((after.reserve_spent, after.reserve_added), (15_000, -19_950))
        february_now = summarise_month(self.session, february, self.subscriptions)
        # The magazine costs 100 in February. The music was not paid when it was closed.
        self.assertEqual((february_now.reserve_spent, february_now.reserve_added), (3_000, -10_000))
        self.assertEqual(reserve_balance(self.session), 200_000 - 15_000 - 19_950 - 3_000 - 10_000)

    def test_insights_compare_with_the_month_before(self):
        def insights():
            plan, summary = self.summarise()
            return month_insights(self.session, plan, summary, self.subscriptions, AFTER)

        self.spend("300", category="Household")
        self.assertEqual(insights().changes, [])  # December has no plan

        self.plan_file.month = "2029-12"
        save_plan(self.session, build_plan(self.session, self.plan_file))
        self.assertEqual(insights().changes, [])  # and no entries

        self.spend("100", day=date(2029, 12, 5), category="Household")
        changes = {change.name: change.difference for change in insights().changes}
        self.assertEqual(changes, {"Household": 20_000, "Entertainment": 19_950})

        result = insights()
        self.assertEqual((result.spent, result.planned), (30_000 + 19_950, 930_000))
        self.assertEqual([p.goal.name for p in result.savings.set_aside], ["Rainy day fund"])
        self.assertFalse(result.is_closed)

    def test_month_with_only_subscription_costs_is_not_compared(self):
        self.plan_file.month = "2030-02"
        save_plan(self.session, build_plan(self.session, self.plan_file))
        self.spend("300", day=date(2030, 2, 5), category="Household")
        plan = finished_plan(self.session, "2030-02", date(2030, 3, 1))
        summary = summarise_month(self.session, plan, self.subscriptions)

        # January has subscription costs, but nobody recorded what was spent.
        insights = month_insights(
            self.session, plan, summary, self.subscriptions, date(2030, 3, 1)
        )

        self.assertEqual(insights.changes, [])

    def test_dashboard_shows_the_running_month(self):
        today = date(2030, 1, 20)
        self.spend("300", category="Household")

        result = build_dashboard(self.session, self.subscriptions, today)

        self.assertEqual((result.month, result.spent), ("2030-01", 30_000 + 19_950))
        self.assertEqual(result.planned, 930_000)
        self.assertEqual([p.goal.name for p in result.savings.set_aside], ["Rainy day fund"])

    def test_dashboard_works_without_a_plan(self):
        result = build_dashboard(self.session, self.subscriptions, date(2030, 2, 10))

        self.assertIsNone(result.spent)
        self.assertEqual(len(result.savings.set_aside), 1)

    def test_spread_expense_counts_a_share_each_month(self):
        self.add("100", category="Household", account="Example Bank", spread_months=3)
        self.session.flush()
        plan, january = self.summarise()

        self.assertEqual(self.household(january), 3_334)
        close_month(self.session, plan, january)
        self.session.flush()
        self.assertEqual(self.household(summarise_month(self.session, plan, [])), 3_334)

        for month, share in (("2030-02", 3_333), ("2030-03", 3_333), ("2030-04", 0)):
            with self.subTest(month=month):
                spent = category_spending(self.session, month, [])
                self.assertEqual(sum(spent.values()), share)

    def household(self, summary: MonthSummary) -> int:
        return next(c.actual for c in summary.categories if c.name == "Household")

    def test_spread_expense_needs_all_its_months_open(self):
        plan, summary = self.summarise()
        close_month(self.session, plan, summary)
        self.session.flush()
        entry = TransactionCreate(
            amount="100",
            date=date(2029, 12, 5),
            category="Household",
            account="Example Bank",
            spread_months=3,
        )

        with self.assertRaisesRegex(ValueError, "2030-01 is closed"):
            require_open_months(self.session, build_transaction(self.session, entry))

    def test_only_payments_for_several_months_are_large(self):
        found = large_payments(self.subscriptions, date(2031, 1, 1), date(2031, 3, 1))

        self.assertEqual(
            [(c.subscription.name, c.due_date) for c in found], [("Magazine", date(2031, 1, 1))]
        )

    def test_payment_needs_the_months_it_is_for_open(self):
        self.plan_file.month = "2030-02"
        save_plan(self.session, build_plan(self.session, self.plan_file))
        february = plan_to_close(self.session, "2030-02", date(2030, 3, 1))
        close_month(
            self.session, february, summarise_month(self.session, february, self.subscriptions)
        )
        self.session.flush()

        # January is still open, but the payment is for February, which cannot count it any more.
        cycle = next_open_cycle(self.subscriptions[0])
        self.assertEqual(cycle.due_date, AFTER)
        pay_cycle(self.session, cycle, 9_950, date(2030, 1, 30))
        with self.assertRaisesRegex(ValueError, "2030-02 is closed"):
            require_open_months(self.session, cycle.transaction)

        # A regular investment is no cost of February, only money that moved in January.
        fund, _ = self.add_fund()
        cycle.subscription.category, cycle.subscription.investment = None, fund
        self.session.flush()
        require_open_months(self.session, cycle.transaction)

    def test_month_must_be_over_and_planned(self):
        with self.assertRaisesRegex(ValueError, "not over yet"):
            plan_to_close(self.session, MONTH, date(2030, 1, 31))
        with self.assertRaisesRegex(ValueError, "no saved plan"):
            plan_to_close(self.session, "2029-12", AFTER)

    def test_saving_a_plan_again_replaces_it(self):
        self.plan_file.lines[0].amount -= 100
        self.plan_file.lines[1].amount += 100
        save_plan(self.session, build_plan(self.session, self.plan_file))

        plan = self.session.scalars(select(AllocationPlan)).one()
        self.assertEqual(sorted(line.amount_paise for line in plan.lines)[-1], 649_900)

    def test_next_months_payment_made_early_costs_nothing_yet(self):
        music = next(s for s in self.subscriptions if s.name == "Music streaming")
        pay_cycle(self.session, next_open_cycle(music), 9_950, date(2030, 1, 30))
        self.session.flush()

        _, summary = self.summarise()
        self.assertEqual(sum(a.amount_paise for a in summary.accruals), 9_950 + 10_000)

    def add_fund(self) -> tuple[Account, Goal]:
        fund = Account(name="Fund", type=AccountType.broker)
        shares = Goal(name="Shares", kind=GoalKind.investment, target_amount_paise=900_000)
        self.session.add_all([fund, shares])
        self.session.flush()
        return fund, shares

    def move(self, amount: str, source: str, target: str) -> None:
        entry = TransactionCreate(
            amount=amount, date=date(2030, 1, 15), account=source, to_account=target
        )
        record_transfer(self.session, build_transaction(self.session, entry))
        self.session.flush()

    def test_investments_of_the_month_are_compared(self):
        self.add_fund()
        for line in self.plan_file.lines:
            if line.goal:
                line.goal, line.investment = None, "Fund"
        save_plan(self.session, build_plan(self.session, self.plan_file))
        self.move("300", "Example Bank", "Fund")
        self.move("40", "Fund", "Example Bank")
        self.move("70", "Example Bank", "Example Wallet")

        _, summary = self.summarise()

        self.assertEqual(
            [(i.name, i.planned, i.added) for i in summary.investments], [("Fund", 50_000, 26_000)]
        )
        self.assertEqual(summary.goals, [])
        self.assertEqual(summary.reserve_added, -19_950 - 26_000)

    def test_invested_money_is_listed_once_whatever_is_linked_later(self):
        fund, shares = self.add_fund()
        link_goal(self.session, shares, fund)
        self.move("300", "Example Bank", "Fund")
        self.move("40", "Fund", "Example Bank")
        plan, before = self.summarise()
        self.assertEqual(
            [(goal.name, goal.added) for goal in before.goals],
            [("Rainy day fund", 0), ("Shares", 26_000)],
        )
        self.assertEqual(before.investments, [])
        close_month(self.session, plan, before)
        self.session.flush()

        unlink_goal(self.session, shares)
        self.session.flush()

        after = summarise_month(self.session, plan, self.subscriptions)
        self.assertEqual((after.goals, after.investments), (before.goals, before.investments))


if __name__ == "__main__":
    unittest.main()
