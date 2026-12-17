import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from live import LiveGear, build_path, sync
from poe_api import ApiError
from test_client_log import AREA, LEVEL


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.root / "Client.txt"
        self.log.write_text(AREA + "\n")
        self.requests = []
        self.reply = {"level": 42}
        self.live = LiveGear("Example", self.log, self.run_worker)
        self.addCleanup(self.live.close)

    def run_worker(self, command, input, timeout):
        self.assertNotEqual(threading.current_thread(), threading.main_thread())
        self.requests.append(json.loads(input))
        return subprocess.CompletedProcess(command, 0, json.dumps(self.reply).encode())

    def settle(self, now):
        self.live.tick(now)
        for job in (self.live.reading, self.live.syncing):
            if job:
                job.result(timeout=5)
        self.live.tick(now)

    def test_startup_zone_and_level_coalesce_without_replaying_log_history(self):
        self.settle(0)
        self.assertEqual(self.live.state.level, 42)
        self.assertIn("G3_town (44)", self.live.labels()[1])
        self.settle(10)
        self.assertEqual(self.requests, [["Example", True]])
        with self.log.open("a") as log:
            log.write(AREA.replace("G3_town", "G3_2") + "\n" + LEVEL + "\n")
        self.settle(11)
        self.settle(12)
        self.assertEqual(self.requests, [["Example", True], ["Example", False]])
        self.assertEqual(self.live.state.level, 43)
        self.assertIn("Gear from level 42", self.live.labels()[0])
        with self.log.open("a") as log:
            log.write(AREA + "\n")
        self.settle(13)
        self.assertIn("Stage G3_2 (44)", self.live.labels()[1])
        self.live.refresh()
        self.live.refresh()
        self.settle(14)
        self.assertEqual(len(self.requests), 2)
        self.settle(21)
        self.assertEqual(self.requests[2:], [["Example", True]])

    def test_burst_during_sync_runs_one_followup_and_preserves_last_good_level_on_error(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def paused(*args, **kwargs):
            release.wait(timeout=5)
            return self.run_worker(*args, **kwargs)

        self.live.run = paused
        self.live.tick(0)
        self.live.refresh()
        self.live.refresh()
        self.live.tick(20)
        release.set()
        self.live.syncing.result(timeout=5)
        self.reply = {"error": "Rate limit", "retry": 60}
        self.settle(20)
        self.assertEqual(len(self.requests), 2)
        self.assertIn("Stale", self.live.labels()[0])
        self.assertEqual(self.live.synced_level, 42)
        self.settle(79)
        self.assertEqual(len(self.requests), 2)
        self.settle(80)
        self.assertEqual(self.requests[2:], [["Example", False]])

    def test_missing_log_keeps_gear_sync_available(self):
        self.log.rename(self.root / "old")
        self.live.tick(0)
        with self.assertRaises(OSError):
            self.live.reading.result(timeout=5)
        self.live.syncing.result(timeout=5)
        self.live.tick(1)
        self.assertIn("manual refresh", self.live.labels()[1])
        self.assertEqual(self.live.synced_level, 42)

    def test_separate_local_files_and_redacted_errors(self):
        with patch.dict("os.environ", LOCALAPPDATA=str(self.root)), patch("live.settings_path"), \
                patch("live.download") as download:
            self.assertEqual(build_path("Example"), build_path("example"))
            self.assertNotEqual(build_path("Example"), build_path("Other"))
            self.assertEqual(build_path("../Escape").parent, self.root / "poe/live")
            download.side_effect = ApiError("Login needed.")
            self.assertEqual(sync("Example", False)["error"], "Login needed.")
            download.side_effect = RuntimeError("secret")
            self.assertNotIn("secret", str(sync("Example", True)))
