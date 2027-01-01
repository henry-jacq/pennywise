"""Runs the export and import against Postgres."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    Goal,
    GoalContribution,
    GoalKind,
    Subscription,
    Transaction,
)
from app.schemas import TransactionCreate
from app.services.accounts import find_holding, record_value
from app.services.billing import next_open_cycle
from app.services.giving import give
from app.services.goals import contribute
from app.services.lookup import find_by_name
from app.services.planning import build_plan, load_plan_file, save_plan
from app.services.reserve import reserve_history
from app.services.savings import link_goal, record_transfer
from app.services.seed import load_seed_file, seed
from app.services.subscriptions import synced_subscriptions
from app.services.tags import add_tags
from app.services.transactions import build_transaction, pay_cycle
from app.services.transfer import clear_data, export_data, import_data, read_file, write_file
from tests.database import DatabaseTestCase
from tests.envelopes import with_envelopes

ROOT = Path(__file__).parent.parent
TODAY = date(2026, 2, 1)


class TransferTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "data.json"

    def fill(self) -> None:
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        plan_file = load_plan_file(ROOT / "plan.example.yaml")
        save_plan(self.session, build_plan(self.session, plan_file))
        subscriptions = synced_subscriptions(self.session, TODAY)
        music = next(s for s in subscriptions if s.name == "Music streaming")
        pay_cycle(self.session, next_open_cycle(music), 9_950, TODAY)
        goal = find_by_name(self.session, Goal, "Rainy day fund")
        contribute(goal, 50_000, TODAY)
        give(self.session, 10_000, goal, TODAY, note="A gift")
        add_tags(next(iter(self.session.scalars(select(Transaction)))), ["music"])
        self.session.flush()

    def clear(self) -> None:
        self.session.expunge_all()
        clear_data(self.session)

    def test_everything_comes_back_the_same(self):
        self.fill()
        before = export_data(self.session)
        write_file(self.path, before)
        self.clear()

        added = import_data(self.session, read_file(self.path))

        self.assertEqual(export_data(self.session), before)
        self.assertEqual(added, sum(len(rows) for rows in before.model_dump().values()))

    def test_linked_goal_and_its_value_come_back(self):
        seed(self.session, load_seed_file(ROOT / "seed.example.toml"))
        fund = Account(name="Fund", type=AccountType.broker)
        goal = find_by_name(self.session, Goal, "Rainy day fund")
        goal.kind = GoalKind.investment
        self.session.add(fund)
        link_goal(self.session, goal, fund)
        entry = TransactionCreate(
            amount="100", date=TODAY, account="Example Bank", to_account="Fund"
        )
        record_transfer(self.session, build_transaction(self.session, entry))
        self.session.flush()
        record_value(self.session, fund, 12_000, TODAY, "Market went up")
        data = export_data(self.session)
        self.clear()

        import_data(self.session, data)

        fund = find_by_name(self.session, Account, "Fund")
        [edit] = find_holding(self.session, fund).edits
        self.assertEqual((edit.value, edit.note), (12_000, "Market went up"))
        self.assertEqual(find_by_name(self.session, Goal, "Rainy day fund").account, fund)
        [contribution] = self.session.scalars(select(GoalContribution))
        self.assertEqual(contribution.transaction.counter_account, fund)

    def test_new_rows_get_free_ids_after_an_import(self):
        self.fill()
        data = export_data(self.session)
        self.clear()
        import_data(self.session, data)
        self.session.add(Account(name="New", type=AccountType.bank))
        self.session.flush()

        ids = list(self.session.scalars(select(Account.id)))
        self.assertEqual(len(ids), 3)
        self.assertEqual(max(ids), max(row.id for row in data.accounts) + 1)

    def test_database_with_data_is_left_alone(self):
        self.fill()

        with self.assertRaisesRegex(ValueError, "already has data in accounts"):
            import_data(self.session, export_data(self.session))
        self.assertEqual(len(self.session.scalars(select(Subscription)).all()), 2)

    def test_empty_database_can_be_exported_and_imported(self):
        self.assertEqual(import_data(self.session, export_data(self.session)), 0)

    def test_file_is_private_and_never_replaced(self):
        data = export_data(self.session)
        write_file(self.path, data)

        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            write_file(self.path, data)

    def test_optional_column_may_be_missing(self):
        self.fill()
        content = json.loads(export_data(self.session).model_dump_json())
        del content["accounts"][0]["notes"]
        self.path.write_text(json.dumps(content), encoding="utf-8")

        self.assertIsNone(read_file(self.path).accounts[0].notes)

    def test_file_from_before_a_table_existed_still_loads(self):
        self.fill()
        content = json.loads(export_data(self.session).model_dump_json())
        del content["valuations"]
        for column in ("tags", "spread_months"):
            del content["transactions"][0][column]
        self.path.write_text(json.dumps(content), encoding="utf-8")
        self.clear()

        self.assertGreater(import_data(self.session, read_file(self.path)), 0)

    def test_file_with_envelopes_still_loads(self):
        self.fill()
        self.path.write_text(json.dumps(with_envelopes(export_data(self.session))), "utf-8")
        self.clear()

        import_data(self.session, read_file(self.path))

        [step] = reserve_history(self.session)
        self.assertEqual(step.balance, 200_000 - 10_000)
        self.assertEqual(step.entry.note, "Held in your envelopes: Repairs ₹1,900.00")
        plan = self.session.scalars(select(AllocationPlan)).one()
        self.assertEqual((plan.reserve_paise, plan.unallocated_paise), (20_000, 0))
        goal = find_by_name(self.session, Goal, "Rainy day fund")
        self.assertEqual(goal.current_amount_paise, 60_000)
        # New rows do not collide with the ones made from the old file.
        give(self.session, 5_000, goal, TODAY)
        self.session.flush()
        self.assertEqual(reserve_history(self.session)[-1].balance, 200_000 - 15_000)

    def test_unusable_files_are_rejected(self):
        self.fill()
        good = json.loads(export_data(self.session).model_dump_json())
        unknown = good | {"accounts": [good["accounts"][0] | {"extra": 1}]}
        cases = [
            ("not json", "Invalid JSON"),
            ("{}", "Field required"),
            (json.dumps(unknown), "extra"),
        ]
        for text, message in cases:
            with self.subTest(message=message):
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    read_file(self.path)


if __name__ == "__main__":
    unittest.main()
