import argparse
import io
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from install import install
from live import LiveGear, build_path, parse_source, sync
from poe_api import ApiError
from test_client_log import AREA, LEVEL


class SourceTest(unittest.TestCase):
    def parse(self, *args, default=None):
        with patch("sys.argv", ["overlay.py", *args]), patch("sys.stderr", io.StringIO()):
            return parse_source(argparse.ArgumentParser(), default=default)

    def test_sources_are_mutually_exclusive(self):
        self.assertEqual(self.parse("build.txt").build, Path("build.txt"))
        self.assertEqual(self.parse(default=Path("build.xml")).build, Path("build.xml"))
        for args in ((), ("--live", ""), ("--live", "../Other"), ("build.xml", "--live", "Example"),
                     ("build.xml", "--client-log", "log")):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.parse(*args)

    @patch("install.subprocess.run")
    def test_shortcut_keeps_the_selected_source(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "Gear Check.lnk", "")
        source = self.parse("--live", "Éxample", "--client-log", "Test Game/Client.txt")
        install(source.build, live=source.live, client_log=source.client_log)
        arguments = run.call_args.kwargs["env"]["GEAR_ARGUMENTS"]
        self.assertEqual(arguments, f'"{Path("overlay.py").resolve()}" --live Éxample '
                                    f'--client-log "{source.client_log.resolve()}"')
        save = Path("fixtures/stormweaver.xml")
        install(save)
        self.assertEqual(run.call_args.kwargs["env"]["GEAR_ARGUMENTS"],
                         f'"{Path("overlay.py").resolve()}" "{save.resolve()}"')


class LiveTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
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

    def test_copy_waits_for_refresh_and_can_use_last_good_gear_on_failure(self):
        self.assertFalse(self.live.ready)
        self.settle(0)
        self.assertTrue(self.live.ready)
        self.live.refresh()
        self.assertFalse(self.live.ready)
        self.reply = {"error": "Offline"}
        self.live.tick(10)
        self.assertFalse(self.live.ready)
        self.settle(10)
        self.assertTrue(self.live.ready)
        self.assertIn("Stale", self.live.labels()[0])

    def test_level_and_zone_each_trigger_a_refresh(self):
        self.settle(0)
        for now, record in ((10, LEVEL), (20, AREA.replace("G3_town", "G3_12"))):
            with self.log.open("a") as log:
                log.write(record + "\n")
            self.settle(now)
            self.settle(now)
        self.assertEqual(self.requests, [["Example", True], ["Example", False], ["Example", False]])

    def test_missing_log_keeps_gear_sync_available(self):
        self.log.rename(self.root / "old")
        self.live.tick(0)
        with self.assertRaises(OSError):
            self.live.reading.result(timeout=5)
        self.live.syncing.result(timeout=5)
        self.live.tick(1)
        self.assertIn("manual refresh", self.live.labels()[1])
        self.assertEqual(self.live.synced_level, 42)

    def test_login_needed_pauses_sync_but_keeps_tracking_until_manual_retry(self):
        self.reply = {"error": "Login needed.", "retry": None}
        self.settle(0)
        with self.log.open("a") as log:
            log.write(LEVEL + "\n")
        self.settle(30)
        self.assertEqual(self.live.state.level, 43)
        self.assertEqual(self.requests, [["Example", True]])
        self.reply = {"level": 43}
        self.live.refresh()
        self.settle(31)
        self.assertTrue(self.live.ready)
        self.assertEqual(self.requests, [["Example", True], ["Example", True]])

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

    def test_live_files_cannot_go_inside_a_checkout(self):
        (self.root / ".git").mkdir()
        with patch.dict("os.environ", LOCALAPPDATA=str(self.root)), self.assertRaises(ValueError):
            build_path("Example")
