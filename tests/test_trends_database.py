"""Checks what each number is compared with, against Postgres."""

import unittest
from datetime import date, timedelta

from app.core.months import month_of
from app.models import Account, AccountType, Goal, Subscription
from app.services.accounts import record_value
from app.services.billing import mark_paid, next_open_cycle, sync_cycles
from app.services.closing import category_spending
from app.services.giving import give
from app.services.lookup import find_by_name
from app.services.reserve import add_to_reserve, reserve_history
from app.services.subscriptions import change_price
from app.services.transactions import pay_cycle
from app.services.trends import (
    Change,
    account_value_changes,
    compare_month,
    end_of_last_month,
    goal_changes,
    monthly_cost_change,
    reserve_by_day,
    reserve_change,
    savings_change,
    total_change,
)
from tests.test_accounts_database import MoneyTestCase

BANK = "Example Bank"


class CompareMonthTest(MoneyTestCase):
    def spend(self, amount: str, day: date, category: str = "Household") -> None:
        self.add(amount, day=day, category=category, account=BANK)

    def compare(self, month: str, today: date):
        return compare_month(self.session, [], month, today)

    def test_running_month_is_compared_with_the_same_days(self):
        self.spend("100", date(2030, 1, 10))
        self.spend("900", date(2030, 1, 11))
        self.spend("120", date(2030, 2, 3))

        self.assertEqual(self.compare("2030-02", date(2030, 2, 10)).spent, Change(12_000, 10_000))

    def test_finished_month_is_compared_with_all_of_the_month_before(self):
        self.spend("100", date(2030, 1, 10))
        self.spend("900", date(2030, 1, 31))
        self.spend("500", date(2030, 2, 3))

        self.assertEqual(self.compare("2030-02", date(2030, 3, 10)).spent, Change(50_000, 100_000))

    def test_longer_month_is_compared_with_all_of_a_shorter_one(self):
        self.spend("100", date(2030, 2, 28))
        self.spend("200", date(2030, 3, 31))

        for day in (28, 30, 31):
            with self.subTest(day=day):
                spent = self.compare("2030-03", date(2030, 3, day)).spent
                self.assertEqual(spent.before, 10_000)

    def test_january_is_compared_with_december(self):
        self.spend("100", date(2029, 12, 10))

        self.assertEqual(self.compare("2030-01", date(2030, 1, 10)).spent, Change(0, 10_000))

    def test_new_and_missing_categories_are_both_listed(self):
        self.spend("100", date(2030, 1, 5))
        self.spend("40", date(2030, 2, 5), "Entertainment")

        self.assertEqual(
            self.compare("2030-02", date(2030, 2, 10)).by_category,
            [("Entertainment", Change(4_000, 0)), ("Household", Change(0, 10_000))],
        )

    def test_month_without_entries_is_no_comparison(self):
        self.add("500", day=date(2030, 2, 1), income="Example salary")
        self.spend("40", date(2030, 2, 5))

        result = self.compare("2030-02", date(2030, 2, 10))

        self.assertEqual(result.received, Change(50_000, None))
        self.assertEqual(result.spent, Change(4_000, None))
        self.assertEqual(result.by_category, [("Household", Change(4_000, None))])

    def test_income_is_compared_too(self):
        self.add("500", day=date(2030, 1, 1), income="Example salary")
        self.add("550", day=date(2030, 2, 1), income="Example salary")

        result = self.compare("2030-02", date(2030, 2, 10))

        self.assertEqual(result.received, Change(55_000, 50_000))

    def test_monthly_cost_counts_from_the_day_it_was_paid(self):
        music = find_by_name(self.session, Subscription, "Music streaming")
        sync_cycles(music, music.anchor_date)
        cycle = next_open_cycle(music)
        mark_paid(cycle, 9_900, cycle.due_date)
        self.session.flush()
        day_before = cycle.due_date - timedelta(days=1)

        for until, cost in ((day_before, 0), (cycle.due_date, 9_900)):
            with self.subTest(until=until):
                spent = category_spending(self.session, month_of(cycle.due_date), [music], until)
                self.assertEqual(sum(spent.values()), cost)

    def test_bill_paid_earlier_than_last_month_is_no_extra_spending(self):
        music = find_by_name(self.session, Subscription, "Music streaming")
        sync_cycles(music, music.anchor_date)
        for _ in range(2):
            cycle = next_open_cycle(music)
            mark_paid(cycle, 9_900, cycle.due_date)
        today = cycle.due_date
        cycle.paid_on = today - timedelta(days=5)
        self.spend("100", end_of_last_month(today).replace(day=1))
        self.session.flush()

        result = compare_month(
            self.session, [music], month_of(today), today - timedelta(days=3)
        )

        self.assertEqual(result.spent, Change(9_900, 19_900))

    def test_spread_expense_counts_from_the_day_it_was_paid(self):
        self.add("90", day=date(2030, 1, 20), category="Household", account=BANK, spread_months=3)

        for day, cost in ((19, 0), (20, 3_000)):
            with self.subTest(day=day):
                spent = category_spending(self.session, "2030-01", [], date(2030, 1, day))
                self.assertEqual(sum(spent.values()), cost)


class CompareWithLastMonthTest(MoneyTestCase):
    def test_end_of_last_month(self):
        cases = [
            (date(2030, 3, 31), date(2030, 2, 28)),
            (date(2028, 3, 1), date(2028, 2, 29)),
            (date(2030, 1, 15), date(2029, 12, 31)),
        ]
        for today, expected in cases:
            with self.subTest(today=today):
                self.assertEqual(end_of_last_month(today), expected)

    def test_account_moves_are_seen_from_the_end_of_last_month(self):
        self.add("100", day=date(2030, 1, 31), category="Household", account=BANK)
        before = account_value_changes(self.session, date(2030, 2, 10))[self.bank.id]
        self.assertEqual(before.now, before.before)

        self.add("40", day=date(2030, 2, 1), category="Household", account=BANK)
        after = account_value_changes(self.session, date(2030, 2, 10))[self.bank.id]
        self.assertEqual(after, Change(before.now - 4_000, before.now))

    def test_savings_follow_the_value_of_an_investment(self):
        fund = Account(name="Fund", type=AccountType.broker, opening_balance_paise=100_000)
        self.session.add(fund)
        self.session.flush()
        saved = savings_change(self.session, date(2030, 1, 31)).now
        record_value(self.session, fund, 80_000, date(2030, 2, 5), "Market fell")
        self.session.flush()

        change = savings_change(self.session, date(2030, 2, 10))

        self.assertEqual(change, Change(saved - 20_000, saved))
        account = account_value_changes(self.session, date(2030, 2, 10))[fund.id]
        self.assertEqual(account, Change(80_000, 100_000))

    def test_goals_without_new_money_are_unchanged(self):
        changes = goal_changes(self.session, date(2030, 2, 10))

        self.assertTrue(changes)
        for change in changes.values():
            self.assertEqual(change.now, change.before)


class ReserveTrendTest(MoneyTestCase):
    """The example data starts with a reserve of 2,000."""

    start = date(2026, 1, 1)

    def put(self, amount_paise: int, day: date) -> None:
        add_to_reserve(self.session, amount_paise, day, None)
        self.session.flush()

    def held(self, today: date) -> dict[date, int]:
        return reserve_by_day(reserve_history(self.session), today)

    def test_reserve_is_compared_with_the_end_of_last_month(self):
        self.put(50_000, date(2030, 1, 31))
        self.put(-20_000, date(2030, 2, 1))
        self.put(70_000, date(2030, 2, 11))

        self.assertEqual(
            reserve_change(self.session, date(2030, 2, 10)), Change(230_000, 250_000)
        )

    def test_without_entries_the_reserve_holds_nothing(self):
        self.assertEqual(reserve_change(self.session, date(2025, 12, 1)), Change(0, 0))
        self.assertEqual(reserve_by_day([], date(2030, 1, 10)), {})

    def test_each_day_shows_what_was_held_at_its_end(self):
        self.put(-250_000, date(2030, 1, 5))
        self.put(10_000, date(2030, 1, 5))

        self.assertEqual(
            self.held(date(2030, 1, 10)),
            {
                self.start: 200_000,
                date(2030, 1, 5): -40_000,
                date(2030, 1, 10): -40_000,
            },
        )

    def test_day_of_the_last_entry_is_not_shown_twice(self):
        self.assertEqual(self.held(self.start), {self.start: 200_000})

    def test_money_given_to_the_emergency_fund_stays_part_of_the_savings(self):
        fund = find_by_name(self.session, Goal, "Rainy day fund")
        before = savings_change(self.session, date(2030, 1, 31)).now
        give(self.session, 50_000, fund, date(2030, 2, 5))
        self.session.flush()
        today = date(2030, 2, 10)

        self.assertEqual(savings_change(self.session, today), Change(before, before))
        self.assertEqual(reserve_change(self.session, today), Change(150_000, 200_000))
        self.assertEqual(goal_changes(self.session, today)[fund.id], Change(50_000, 0))

    def test_regular_investment_is_savings_and_not_spending(self):
        fund = Account(name="Fund", type=AccountType.broker)
        sip = find_by_name(self.session, Subscription, "Music streaming")
        sip.category, sip.investment = None, fund
        self.session.flush()
        sync_cycles(sip, sip.anchor_date)
        cycle = next_open_cycle(sip)
        before = savings_change(self.session, cycle.due_date).now
        pay_cycle(self.session, cycle, 9_950, cycle.due_date)
        self.session.flush()

        self.assertEqual(savings_change(self.session, cycle.due_date).now, before + 9_950)
        month = compare_month(self.session, [sip], month_of(cycle.due_date), cycle.due_date)
        self.assertEqual(month.spent.now, 0)


class SubscriptionCostTest(MoneyTestCase):
    def test_price_rise_shows_and_a_new_subscription_has_nothing_to_compare_with(self):
        music = find_by_name(self.session, Subscription, "Music streaming")
        start = music.prices[0].effective_from
        self.assertIsNone(monthly_cost_change(music, start).before)

        old_cost = music.monthly_accrual_paise(start)
        rise = date(start.year + 1, start.month, 1)
        change_price(music, music.prices[0].amount_paise * 2, rise, start)

        self.assertEqual(monthly_cost_change(music, rise), Change(old_cost * 2, old_cost))

    def test_rise_within_a_month_of_the_first_price_shows(self):
        music = find_by_name(self.session, Subscription, "Music streaming")
        start = music.prices[0].effective_from
        old_cost = music.monthly_accrual_paise(start)
        rise = start + timedelta(days=5)
        change_price(music, music.prices[0].amount_paise * 2, rise, start)
        self.session.flush()

        self.assertEqual(monthly_cost_change(music, rise), Change(old_cost * 2, old_cost))

    def test_total_counts_unknown_amounts_as_unchanged(self):
        changes = [Change(120, 100), Change(50, None)]

        self.assertEqual(total_change(changes), Change(170, 150))
        self.assertEqual(total_change([]), Change(0, 0))


if __name__ == "__main__":
    unittest.main()
