from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
from textwrap import dedent
import unittest
from unittest.mock import patch

import parallel_unittest


class ParallelTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(sys, "path", [str(self.folder), *sys.path]))
        self.enterContext(patch.dict(os.environ, PYTHONPATH=str(self.folder), POE_PARALLEL_WORKER="0"))
        self.out, self.err = io.StringIO(), io.StringIO()

    def module(self, source):
        name = "sample_" + str(len(list(self.folder.glob("*.py"))))
        (self.folder / f"{name}.py").write_text("import os, sys, unittest\n" + dedent(source))
        self.addCleanup(sys.modules.pop, name, None)
        tests = unittest.TestLoader().loadTestsFromName(name)
        return parallel_unittest.wrap_module(name, tests)

    def run_modules(self, *modules, failfast=False):
        result = unittest.TestResult()
        result.failfast = failfast
        with redirect_stdout(self.out), redirect_stderr(self.err):
            unittest.TestSuite(modules).run(result)
        return result

    def test_worker_outcomes_and_output(self):
        first = self.module("""
            class Cases(unittest.TestCase):
                def test_failure(self):
                    print("not JSON", os.getpid())
                    print("diagnostic", file=sys.stderr)
                    self.fail("broken assertion")
                def test_error(self):
                    raise ValueError("broken setup")
                @unittest.skip("offline")
                def test_skipped(self):
                    pass
                @unittest.expectedFailure
                def test_known(self):
                    self.fail("known")
                @unittest.expectedFailure
                def test_surprise(self):
                    pass
        """)
        second = self.module("""
            class Cases(unittest.TestCase):
                def test_subtests(self):
                    with self.subTest(value=1):
                        self.fail("first")
                    with self.subTest(value=2):
                        raise LookupError("second")
                    with self.subTest(value=3):
                        self.skipTest("third")
        """)
        result = self.run_modules(first, second)
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(result.testsRun, 6)
        self.assertEqual(len(result.failures), 2)
        self.assertEqual(len(result.errors), 2)
        self.assertIn("AssertionError: broken assertion", result.failures[0][1])
        self.assertIn("ValueError: broken setup", result.errors[0][1])
        self.assertIn("value=1", result.failures[1][0].id())
        self.assertIn("AssertionError: first", result.failures[1][1])
        self.assertIn("value=2", result.errors[1][0].id())
        self.assertIn("LookupError: second", result.errors[1][1])
        self.assertEqual([reason for _, reason in result.skipped], ["offline", "third"])
        self.assertIn("value=3", result.skipped[1][0].id())
        self.assertEqual(len(result.expectedFailures), 1)
        self.assertEqual(len(result.unexpectedSuccesses), 1)
        self.assertIn("not JSON", self.out.getvalue())
        self.assertNotIn(str(os.getpid()), self.out.getvalue())
        self.assertEqual(self.err.getvalue(), "diagnostic\n")

    def test_fixture_errors_do_not_count_as_tests(self):
        first = self.module("""
            def setUpModule():
                raise RuntimeError("setup")
            class Cases(unittest.TestCase):
                def test_never(self):
                    self.fail()
        """)
        second = self.module("""
            def tearDownModule():
                raise RuntimeError("teardown")
            class Broken(unittest.TestCase):
                @classmethod
                def setUpClass(cls):
                    raise RuntimeError("before")
                def test_never(self):
                    self.fail()
            class Ready(unittest.TestCase):
                @classmethod
                def tearDownClass(cls):
                    raise RuntimeError("after")
                def test_ok(self):
                    pass
        """)
        result = self.run_modules(first, second)
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(result.testsRun, 1)
        self.assertEqual([test.id().split()[0] for test, _ in result.errors],
                         ["setUpModule", "setUpClass", "tearDownClass", "tearDownModule"])
        self.assertFalse(result.failures)

    def test_worker_exit_is_an_error_even_without_a_result_file(self):
        for code in (0, 17):
            with self.subTest(code=code):
                first = self.module(f"""
                    class Crash(unittest.TestCase):
                        def test_exit(self):
                            if os.environ["POE_PARALLEL_WORKER"] == "1":
                                os._exit({code})
                            self.fail()
                """)
                second = self.module("""
                    class More(unittest.TestCase):
                        def test_ok(self):
                            pass
                """)
                result = self.run_modules(first, second)
                self.assertFalse(result.wasSuccessful())
                self.assertEqual(len(result.errors), 1)
                self.assertIn("parallel worker", result.errors[0][0].id())
                if code:
                    self.assertIn(str(code), result.errors[0][1])

    def test_single_module_runs_locally(self):
        suite = self.module(f"""
            class Local(unittest.TestCase):
                def test_pid(self):
                    self.assertEqual(os.getpid(), {os.getpid()})
        """)
        result = self.run_modules(suite)
        self.assertTrue(result.wasSuccessful(), result.errors + result.failures)
        self.assertEqual(result.testsRun, 1)

    def test_screen_tests_stay_together_and_every_id_runs_once(self):
        drag = "test_desktop.DesktopTest.test_drag_follows_game_and_survives_restart"
        tray = "test_desktop.DesktopTest.test_tray_quit_exits_mainloop_cleanly"
        visible = [drag, "test_desktop.DesktopTest.test_new_visible_journey"]
        names = visible + [
            tray,
            "test_engine.SharedEngine.test_worktree_removal_preserves_engine",
            "test_compare.TooltipParity.test_invalid_inputs",
            "test_compare.TooltipParity.test_bows",
            "test_compare.WorkerTests.test_timeout_during_write_and_unexpected_exit_are_recoverable",
            "test_compare.TooltipParity.test_full_dps",
            "test_hybrid.HybridComparison.test_new_case",
        ]
        for cpus in (4, 12):
            with self.subTest(cpus=cpus), patch("os.cpu_count", return_value=cpus):
                groups = parallel_unittest._buckets(names)
                self.assertLessEqual(len(groups), cpus)
                screen = next(group for group in groups if drag in group)
                self.assertEqual([name for name in screen if name.startswith("test_desktop.")], visible)
                self.assertNotIn(tray, screen)
                self.assertCountEqual([name for group in groups for name in group], names)

    def test_keep_warm_builds_together_and_distribute_cold_starts(self):
        bows = "test_compare.TooltipParity.test_bows"
        armour = "test_compare.TooltipParity.test_body_armour"
        piped = "test_compare.WorkerTests.test_piped_item_and_file_use_the_warmed_worker"
        switch = "test_compare.WorkerTests.test_switches_groups_and_effects_then_restores_the_saved_selection"
        timeout = "test_compare.WorkerTests.test_timeout_during_write_and_unexpected_exit_are_recoverable"
        live = "test_live_build.LiveBuildTest.test_stock_import_and_comparison"
        recovery = "test_compare.TooltipParity.test_corrupt_first_build_recovers"
        belt = "test_compare.TooltipParity.test_stormweaver_belt"
        names = [armour, bows, piped, switch, timeout, live, recovery, belt,
                 "test_desktop.DesktopTest.test_drag_follows_game_and_survives_restart",
                 "test_engine.SharedEngine.test_worktree_removal_preserves_engine",
                 "test_compare.TooltipParity.test_invalid_inputs",
                 "test_compare.TooltipParity.test_full_dps",
                 "test_compare.TooltipParity.test_unique_item_lookup"]
        for cpus in (4, 12):
            with self.subTest(cpus=cpus), patch("os.cpu_count", return_value=cpus):
                groups = parallel_unittest._buckets(names)
                self.assertCountEqual([name for group in groups for name in group], names)
                self.assertLessEqual(len(groups), cpus)
                if cpus == 4:
                    self.assertEqual(len(groups), cpus)
                    self.assertTrue(all(len(group) >= 2 for group in groups))
                deadeye = next(group for group in groups if bows in group)
                self.assertLess(deadeye.index(bows), deadeye.index(armour))
                warm = next(group for group in groups if piped in group)
                self.assertLess(warm.index(live), warm.index(piped))
                self.assertIn(switch, warm)
                self.assertNotIn(timeout, warm)
                recovered = next(group for group in groups if recovery in group)
                self.assertLess(recovered.index(recovery), recovered.index(belt))

    def test_worker_never_registers_more_workers(self):
        with patch.dict(os.environ, POE_PARALLEL_WORKER="1"):
            tests = unittest.TestSuite([unittest.FunctionTestCase(lambda: None)])
            self.assertIs(parallel_unittest.wrap_module("sample", tests), tests)

    def test_failfast_stops_replay(self):
        first = self.module("""
            class Early(unittest.TestCase):
                def test_failure(self):
                    self.fail()
        """)
        second = self.module("""
            class Late(unittest.TestCase):
                def test_later(self):
                    print("later")
        """)
        result = self.run_modules(first, second, failfast=True)
        self.assertTrue(result.shouldStop)
        self.assertEqual(len(result.failures), 1)
        self.assertEqual(result.testsRun, 1)
        self.assertEqual(self.out.getvalue(), "")

    def test_custom_result_that_consumes_failures_does_not_crash(self):
        class ConsumingResult(unittest.TestResult):
            def __init__(self):
                super().__init__()
                self.seen = []

            def addFailure(self, test, err):
                self.seen.append((test.id(), str(err[1])))

        case = unittest.FunctionTestCase(lambda: None)
        result = ConsumingResult()
        record = dict(name=case.id(), events=[("failure", "boom", None)], stdout="", stderr="", elapsed=0.01)
        parallel_unittest._replay(result, case, record)
        self.assertEqual(result.seen, [(case.id(), "boom")])
        self.assertEqual(result.failures, [])


def load_tests(loader, standard_tests, pattern):
    return parallel_unittest.wrap_module(__name__, standard_tests)
