"""Merges the changes of two devices against Postgres. Both use the real services to make them."""

import tempfile
import unittest
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    BillingCycle,
    CategoryKind,
    CycleStatus,
    Envelope,
    ExpenseCategory,
    Goal,
    GoalKind,
    Transaction,
)
from app.schemas import PlanFile, TransactionCreate
from app.services.assigning import assign, money_to_assign
from app.services.billing import next_open_cycle
from app.services.closing import close_month, plan_to_close, summarise_month
from app.services.goals import contribute
from app.services.lookup import find_by_name
from app.services.planning import build_plan, line_name, load_plan_file, save_plan
from app.services.savings import link_goal, record_transfer
from app.services.seed import load_seed_file, seed
from app.services.subscriptions import synced_subscription, synced_subscriptions
from app.services.sync import Shared, compare, latest, read_versions, sync
from app.services.transactions import build_transaction, delete_transaction, pay_cycle
from app.services.transfer import clear_data, import_data
from tests.database import DatabaseTestCase

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 2, 1)
START = datetime(2030, 1, 1, tzinfo=timezone.utc)


class MergeTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.minutes = 0
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        synced_subscriptions(self.session, TODAY)
        self.spend("9", "before")
        self.sync("laptop")

    def sync(self, device: str) -> None:
        self.minutes += 1
        sync(self.session, Shared(self.folder, device, START + timedelta(minutes=self.minutes)))
        self.session.flush()
        self.session.expire_all()

    def on_phone(self, change: Callable[[], None]) -> None:
        """Make a change on another device that has the same data, then return to this one."""
        phone = self.session.begin_nested()
        change()
        self.session.flush()
        self.sync("phone")
        phone.rollback()
        self.session.expire_all()

    def spend(self, amount: str, note: str) -> None:
        entry = TransactionCreate(
            amount=amount, date=TODAY, category="Household", account="Example Bank", note=note
        )
        self.session.add(build_transaction(self.session, entry))
        self.session.flush()

    def pay_music(self) -> None:
        music = synced_subscription(self.session, "Music streaming", TODAY)
        pay_cycle(next_open_cycle(music), 9_950, TODAY)
        self.session.flush()

    def save_plan(self, change: Callable[[PlanFile], None] = lambda plan: None) -> None:
        plan_file = load_plan_file(ROOT / "plan.example.yaml")
        change(plan_file)
        save_plan(self.session, build_plan(self.session, plan_file))
        self.session.flush()

    def notes(self) -> list[str | None]:
        return sorted(note or "" for note in self.session.scalars(select(Transaction.description)))

    def assert_refused(self, message: str) -> None:
        with self.assertRaisesRegex(ValueError, message):
            self.sync("laptop")
        self.assertEqual(len(latest(read_versions(self.folder))), 2)

    def test_entries_of_both_devices_are_kept(self):
        self.on_phone(lambda: self.spend("20", "phone"))
        self.spend("10", "laptop")
        self.sync("laptop")

        self.assertEqual(self.notes(), ["before", "laptop", "phone"])
        self.assertEqual(len(latest(read_versions(self.folder))), 1)

    def test_equal_entries_are_two_entries(self):
        self.on_phone(lambda: self.spend("20", "bus"))
        self.spend("20", "bus")
        self.sync("laptop")

        self.assertEqual(self.notes(), ["before", "bus", "bus"])

    def test_payment_stays_linked_to_its_own_transaction(self):
        def pay_and_save() -> None:
            self.pay_music()
            contribute(find_by_name(self.session, Goal, "Rainy day fund"), 50_000, TODAY)

        for payer in ("phone", "laptop"):
            with self.subTest(payer=payer):
                attempt = self.session.begin_nested()
                before = {path.name for path in self.folder.iterdir()}
                if payer == "phone":
                    self.on_phone(pay_and_save)
                    self.spend("10", "laptop")
                else:
                    self.on_phone(lambda: self.spend("10", "phone"))
                    pay_and_save()
                self.sync("laptop")

                query = select(BillingCycle).where(BillingCycle.transaction_id.is_not(None))
                cycle = self.session.scalars(query).one()
                self.assertEqual(cycle.status, CycleStatus.paid)
                self.assertEqual(cycle.transaction.amount_paise, 9_950)
                self.assertEqual(cycle.transaction.subscription.name, "Music streaming")
                goal = find_by_name(self.session, Goal, "Rainy day fund")
                self.assertEqual(goal.current_amount_paise, 50_000)

                attempt.rollback()
                self.session.expire_all()
                for path in self.folder.iterdir():
                    if path.name not in before:
                        path.unlink()

    def test_deleted_entry_stays_deleted(self):
        def delete_first() -> None:
            delete_transaction(self.session, self.session.scalars(select(Transaction)).one())

        self.on_phone(delete_first)
        self.spend("10", "laptop")
        self.sync("laptop")

        self.assertEqual(self.notes(), ["laptop"])

    def test_plan_points_at_the_right_new_category(self):
        def add_category(name: str) -> None:
            self.session.add(ExpenseCategory(name=name, kind=CategoryKind.essential))
            self.session.flush()

        def plan_with_books() -> None:
            add_category("Books")
            self.save_plan(lambda plan: setattr(plan.lines[0], "category", "Books"))

        self.on_phone(plan_with_books)
        add_category("Pets")
        self.sync("laptop")

        plan = self.session.scalars(select(AllocationPlan)).one()
        names = {line_name(self.session, line) for line in plan.lines}
        self.assertIn("Books", names)
        self.assertNotIn("Pets", names)

    def test_same_plan_saved_twice_is_one_plan(self):
        self.on_phone(self.save_plan)
        self.save_plan()
        self.sync("laptop")

        self.assertEqual(len(self.session.scalars(select(AllocationPlan)).one().lines), 4)

    def test_different_plans_for_one_month_are_refused(self):
        def move_100(plan: PlanFile) -> None:
            plan.lines[0].amount -= 100
            plan.lines[1].amount += 100

        self.on_phone(self.save_plan)
        self.save_plan(move_100)

        self.assert_refused("break a rule of the database")

    def test_paying_the_same_subscription_twice_is_refused(self):
        self.on_phone(self.pay_music)
        music = synced_subscription(self.session, "Music streaming", TODAY)
        pay_cycle(next_open_cycle(music), 10_000, TODAY)

        self.assert_refused("both changed .* in billing cycles")
        newest = latest(read_versions(self.folder))
        _, differences = compare(newest[0], newest)
        self.assertEqual([d.table for d in differences], ["billing cycles"])
        self.assertIn("actual_amount_paise", differences[0].values)

    def test_closed_month_is_never_merged(self):
        def close() -> None:
            self.save_plan()
            after = date(2030, 2, 1)
            plan = plan_to_close(self.session, "2030-01", after)
            close_month(self.session, plan, summarise_month(self.session, plan, []))

        self.on_phone(close)
        self.spend("10", "laptop")

        self.assert_refused("closed a month")

    def test_assignments_of_both_devices_stay_linked(self):
        self.save_plan()
        plan = plan_to_close(self.session, "2030-01", date(2030, 2, 1))
        close_month(self.session, plan, summarise_month(self.session, plan, []))
        plan.left_over_paise = 100_000
        self.sync("laptop")
        fund = find_by_name(self.session, Goal, "Rainy day fund")
        repairs = find_by_name(self.session, Envelope, "Repairs")

        self.on_phone(lambda: assign(self.session, 10_000, fund, date(2030, 2, 2)))
        assign(self.session, 20_000, repairs, date(2030, 2, 2))
        self.session.flush()
        self.sync("laptop")

        self.assertEqual(money_to_assign(self.session), 100_000 - 30_000)
        [contribution] = fund.contributions
        self.assertEqual(contribution.assignment.goal, fund)
        self.assertEqual(contribution.assignment.amount_paise, 10_000)
        self.assertEqual(repairs.current_balance_paise, 20_000 + 20_000)

    def test_transfers_of_both_devices_keep_their_goal_entries(self):
        def invest(amount: str) -> None:
            entry = TransactionCreate(
                amount=amount, date=TODAY, account="Example Bank", to_account="Fund"
            )
            record_transfer(self.session, build_transaction(self.session, entry))
            self.session.flush()

        goal = find_by_name(self.session, Goal, "Rainy day fund")
        goal.kind = GoalKind.investment
        fund = Account(name="Fund", type=AccountType.broker)
        self.session.add(fund)
        link_goal(self.session, goal, fund)
        self.sync("laptop")

        self.on_phone(lambda: invest("20"))
        self.spend("5", "laptop")
        invest("10")
        self.sync("laptop")

        entries = {c.amount_paise: c.transaction.amount_paise for c in goal.contributions}
        self.assertEqual(entries, {1_000: 1_000, 2_000: 2_000})

    def test_every_device_makes_the_same_merge(self):
        self.on_phone(lambda: self.spend("20", "phone"))
        self.spend("10", "laptop")
        self.sync("laptop")
        (merged,) = latest(read_versions(self.folder))
        path = self.folder / f"{merged.id}.json"
        content = path.read_bytes()
        path.unlink()

        phone_version = next(v for v in latest(read_versions(self.folder)) if v.device == "phone")
        clear_data(self.session)
        import_data(self.session, phone_version.data)
        self.sync("phone")

        self.assertEqual(path.read_bytes(), content)


if __name__ == "__main__":
    unittest.main()
