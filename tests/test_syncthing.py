import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from app.core.config import SyncthingSettings
from app.core.syncthing import wait_for_files

SETTINGS = SyncthingSettings("http://127.0.0.1:8384", "secret")
FOLDER = Path("/data/shared")


def answers(connected: bool = True, missing: list[int] | None = None, path: str = str(FOLDER)):
    """What Syncthing says. `missing` holds the files still needed at each question."""
    remaining = missing or [0]
    fixed = {
        "config/folders": [
            {"id": "money", "path": path, "devices": [{"deviceID": "ME"}, {"deviceID": "PC"}]}
        ],
        "config/devices": [
            {"deviceID": "ME", "name": "Laptop"},
            {"deviceID": "PC", "name": "Desktop"},
        ],
        "system/connections": {"connections": {"PC": {"connected": connected}}},
        "stats/device": {"PC": {"lastSeen": "1970-01-01T05:30:00+05:30"}},
    }

    def answer(settings: SyncthingSettings, question: str) -> object:
        if question.startswith("db/status"):
            return {"needTotalItems": remaining.pop(0) if len(remaining) > 1 else remaining[0]}
        return fixed[question]

    return patch("app.core.syncthing._get", side_effect=answer)


@patch("app.core.syncthing.time.sleep")
class WaitForFilesTest(unittest.TestCase):
    def test_quiet_when_everything_arrived(self, sleep):
        with answers():
            self.assertIsNone(wait_for_files(SETTINGS, FOLDER))
        sleep.assert_not_called()

    def test_waits_for_files_that_are_arriving(self, sleep):
        with answers(missing=[2, 1, 0]):
            self.assertIsNone(wait_for_files(SETTINGS, FOLDER))
        self.assertEqual(sleep.call_count, 2)

    def test_stops_waiting_at_some_point(self, sleep):
        with answers(missing=[1]), patch("app.core.syncthing.MAX_WAIT_SECONDS", -1):
            self.assertIn("still receiving", wait_for_files(SETTINGS, FOLDER))

    def test_names_devices_when_none_is_connected(self, sleep):
        with answers(connected=False):
            warning = wait_for_files(SETTINGS, FOLDER)

        self.assertIn("Desktop never seen", warning)
        self.assertNotIn("Laptop", warning)

    def test_folder_must_be_shared(self, sleep):
        with answers(path="/elsewhere"):
            self.assertIn("does not share /data/shared", wait_for_files(SETTINGS, FOLDER))

    def test_unreachable_syncthing_is_only_a_warning(self, sleep):
        with patch("app.core.syncthing.urlopen", side_effect=URLError("refused")):
            warning = wait_for_files(SETTINGS, FOLDER)

        self.assertIn("could not be asked", warning)
        self.assertNotIn("secret", warning)


if __name__ == "__main__":
    unittest.main()
