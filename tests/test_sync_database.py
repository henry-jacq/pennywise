"""Runs the sync against Postgres. One database plays this device, the folder holds the others."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select

from app.models import Account, SyncState
from app.services.seed import load_seed_file, seed
from app.services.sync import (
    KEPT_VERSIONS,
    Difference,
    Shared,
    Version,
    compare,
    keep,
    latest,
    read_versions,
    sync,
    write_version,
)
from app.services.transfer import clear_data, has_data
from tests.database import DatabaseTestCase

EXAMPLE_FILE = Path(__file__).parent.parent / "seed.example.toml"
START = datetime(2030, 1, 1, tzinfo=timezone.utc)


class SyncTest(DatabaseTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.minutes = 0
        seed(self.session, load_seed_file(EXAMPLE_FILE))

    def shared(self) -> Shared:
        self.minutes += 1
        return Shared(self.folder, "laptop", START + timedelta(minutes=self.minutes))

    def sync(self) -> Version | None:
        loaded = sync(self.session, self.shared())
        self.session.flush()
        self.session.expire_all()
        return loaded

    def rename_bank(self, name: str) -> None:
        account = self.session.scalars(select(Account).order_by(Account.id)).first()
        account.name = name
        self.session.flush()

    def bank(self) -> str:
        return self.session.scalars(select(Account.name).order_by(Account.id)).first()

    def newest(self) -> list[Version]:
        return latest(read_versions(self.folder))

    def change_on_phone(self, base: Version, name: str) -> Version:
        """Another device starts from a version and shares its own change."""
        data = base.data.model_copy(deep=True)
        data.accounts[0].name = name
        version = Version(
            id=name.lower().ljust(32, "0"),
            replaces=[*base.replaces, base.id],
            device="phone",
            saved_at=self.shared().now,
            data=data,
        )
        write_version(self.folder, version)
        return version

    def test_only_changes_are_shared(self):
        self.assertIsNone(self.sync())
        self.assertIsNone(self.sync())
        self.assertEqual(len(read_versions(self.folder)), 1)

        self.rename_bank("Changed")
        self.sync()
        self.assertEqual(len(read_versions(self.folder)), 2)
        self.assertEqual(self.newest()[0].data.accounts[0].name, "Changed")

    def test_new_device_gets_everything(self):
        self.sync()
        clear_data(self.session)
        self.session.execute(delete(SyncState))
        self.session.expire_all()

        self.assertEqual(self.sync().device, "laptop")
        self.assertEqual(self.bank(), "Example Bank")

    def test_newer_data_is_loaded(self):
        self.sync()
        self.change_on_phone(self.newest()[0], "Phone")

        self.assertEqual(self.sync().device, "phone")
        self.assertEqual(self.bank(), "Phone")
        self.assertIsNone(self.sync())

    def test_contradicting_changes_stop_the_sync_and_keep_both(self):
        self.sync()
        self.change_on_phone(self.newest()[0], "Phone")
        self.rename_bank("Laptop")

        for _ in range(2):  # trying again must not add more versions
            with self.assertRaisesRegex(ValueError, "both changed Example Bank in accounts"):
                self.sync()
        self.assertEqual(self.bank(), "Laptop")
        self.assertEqual(
            sorted(v.data.accounts[0].name for v in self.newest()), ["Laptop", "Phone"]
        )

    def test_keeping_one_version_settles_the_conflict(self):
        self.sync()
        phone = self.change_on_phone(self.newest()[0], "Phone")
        self.rename_bank("Laptop")
        with self.assertRaises(ValueError):
            self.sync()
        with self.assertRaisesRegex(ValueError, "'nope' not found"):
            keep(self.shared(), "nope")

        keep(self.shared(), phone.name)
        self.sync()

        self.assertEqual(self.bank(), "Phone")
        with self.assertRaisesRegex(ValueError, "no conflict"):
            keep(self.shared(), phone.name)

    def test_differences_are_named(self):
        self.sync()
        base = self.newest()[0]
        first, second = self.change_on_phone(base, "One"), self.change_on_phone(base, "Two")

        transactions, (difference,) = compare(first, [first, second])
        self.assertEqual(transactions, [])
        self.assertEqual(difference, Difference("accounts", "One", {"name": "One"}))

    def test_same_change_on_both_devices_is_no_conflict(self):
        self.sync()
        base = self.newest()[0]
        self.rename_bank("Same")
        self.sync()
        mine = self.newest()[0]
        # The phone already shared this exact data, and this device has not noticed yet.
        (self.folder / f"{mine.id}.json").unlink()
        twin = mine.model_copy(update={"id": "f" * 32, "replaces": [base.id], "device": "phone"})
        write_version(self.folder, twin)

        self.assertIsNone(self.sync())
        self.assertEqual([version.id for version in self.newest()], [twin.id])

    def test_old_versions_are_removed_but_a_late_device_still_catches_up(self):
        self.sync()
        version = self.newest()[0]
        for number in range(KEPT_VERSIONS + 5):
            version = self.change_on_phone(version, f"Phone{number}")

        self.assertEqual(self.sync().device, "phone")
        self.assertEqual(len(read_versions(self.folder)), KEPT_VERSIONS + 1)
        self.assertEqual(self.bank(), f"Phone{KEPT_VERSIONS + 4}")

    def test_new_folder_receives_the_data(self):
        self.sync()
        for path in self.folder.glob("*.json"):
            path.unlink()

        self.sync()
        self.assertEqual(len(self.newest()), 1)

    def test_nothing_is_shared_from_an_empty_database(self):
        clear_data(self.session)

        self.assertIsNone(self.sync())
        self.assertFalse(has_data(self.session))
        self.assertEqual(read_versions(self.folder), [])

    def test_problems_with_the_folder_are_reported(self):
        (self.folder / "broken.json").write_text('{"id": ', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "cannot be read"):
            self.sync()

        self.folder = self.folder / "missing"
        with self.assertRaisesRegex(ValueError, "does not exist"):
            self.sync()


if __name__ == "__main__":
    unittest.main()
