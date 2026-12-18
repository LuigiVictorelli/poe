"""Run the expensive unittest modules in parallel, replaying in discovery order."""

import atexit
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import weakref


# Each row runs in a separate process. Within a row, keep cases that use
# the same XML together because a Lua state retains only its last build.
_WORKLOADS = (
    ({"test_desktop"},),  # Visible journeys share the desktop.
    ({"test_engine"},),
    (
        {"test_reinstall_with_spaces_and_accents", "test_missing_save_without_console_shows_a_dialog"},
        {"test_invalid_inputs"},
        {"test_parallel_unittest", "test_progression"},
    ),
    (
        {"test_bows"},  # Overlap the piped CLI with loading Deadeye.
        {"test_incompatible_weapon", "test_body_armour", "test_ring_occupancy_and_indirect_offhand_loss",
         "test_active_weapon_lock_beats_bow_damage", "test_both_deadeye_ring_caps"},
        {"test_ring_slots_with_build_code"},
        {"test_current_tree_focus", "test_alternate_skill_cannot_change_weapon_set", "test_closed_advanced_items",
         "test_lich_uncertain_quality"},
        {"test_disabled_gem_penalty_and_unascended_identity", "test_weapon_sets_keep_their_slot_ids_separate_from_the_display_label"},
    ),
    ({"test_live_build"}, {"test_compare.WorkerTests"}),
    (
        {"test_full_dps", "test_full_dps_keeps_configured_count", "test_closed_pathfinder_bow",
         "test_pathfinder_uncertain_rotation"},
        {"test_minion", "test_rhoa_aliases_and_minion_metric", "test_alternate_effect_in_a_group_and_ambiguous_gem_alias",
         "test_minion_metric_and_uncertain_rotation_or_quality"},
    ),
    (
        {"*"},  # Saved Stormweaver, then variants.
        {"test_level_attributes_and_existing_deficits_are_distinct", "test_conflicting_live_level_and_new_dexterity_deficit"},
        {"test_alternate_skill_drives_activation_and_swap_until_removed"},
        {"test_saved_and_reduced_regen_with_no_model"},
        {"test_selected_skill_granted_by_outgoing_staff", "test_item_grant_removed_even_if_pob_retains_the_saved_group"},
    ),
    (
        {"test_tray_quit_exits_mainloop_cleanly"},  # Hidden window with its own mutex.
        {"test_timeout_during_write_and_unexpected_exit_are_recoverable"},
    ),
    (
        {"test_corrupt_first_build_recovers"},
        {"test_stormweaver_belt"},
        {"test_class_and_allocated_passive_restrictions_preserve_legacy_requirements"},
        {"test_cannot_use_strength_from_either_item_in_replaced_slot", "test_worsened_skill_and_support_shortfalls",
         "test_only_one_ring_breaks_a_gem", "test_unfurled_finger_exposes_an_empty_third_ring"},
    ),
)
_ORDER = {key: (bucket, rank) for bucket, workload in enumerate(_WORKLOADS)
          for rank, keys in enumerate(workload) for key in keys}


def _order(name):
    case, _, method = name.rpartition(".")
    module, _, _ = case.partition(".")
    return _ORDER.get(method) or _ORDER.get(case) or _ORDER.get(module) or _ORDER["*"]


def _buckets(names):
    groups = [[] for _ in _WORKLOADS]
    for (bucket, _), name in sorted((_order(name), name) for name in names):
        groups[bucket].append(name)
    groups = [group for group in groups if group]
    # Fold whole workloads onto smaller machines without splitting warm builds.
    slots = os.cpu_count() or 1
    for index, group in enumerate(groups[slots:]):
        groups[index % slots].extend(group)
    return groups[:slots]


class _Recorder(unittest.TestResult):
    """Record unittest callbacks. The log files also capture output from child processes."""

    def __init__(self, stdout, stderr):
        super().__init__()
        self.stdout, self.stderr = stdout, stderr
        self.records = []
        self.events = None

    def startTest(self, test):
        super().startTest(test)
        self.events = []
        self.elapsed = None

    def addDuration(self, test, elapsed):
        self.elapsed = elapsed

    def capture(self, record):
        sys.stdout.flush()
        sys.stderr.flush()
        record["stdout"] = record.get("stdout", "") + self.stdout.read()
        record["stderr"] = record.get("stderr", "") + self.stderr.read()

    def stopTest(self, test):
        record = dict(name=test.id(), events=self.events, elapsed=self.elapsed)
        self.capture(record)
        self.records.append(record)
        self.events = None
        super().stopTest(test)

    def _event(self, test, kind, detail=None):
        sub = test._subDescription() if isinstance(test, unittest.case._SubTest) else None
        event = (kind, detail, sub)
        if self.events is None:
            # Module and class fixtures report errors/skips without startTest.
            record = dict(fixture=test.id(), events=[event])
            self.capture(record)
            self.records.append(record)
        else:
            self.events.append(event)

    def addSuccess(self, test):
        self._event(test, "ok")

    def addFailure(self, test, err):
        self._event(test, "failure", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        self._event(test, "error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        self._event(test, "skipped", reason)

    def addExpectedFailure(self, test, err):
        self._event(test, "expectedFailure", self._exc_info_to_string(err, test))

    def addUnexpectedSuccess(self, test):
        self._event(test, "unexpectedSuccess")

    def addSubTest(self, test, subtest, err):
        if err is not None:
            kind = "failure" if issubclass(err[0], test.failureException) else "error"
            self._event(subtest, kind, self._exc_info_to_string(err, test))


def _worker(path, names):
    with (path.with_suffix(".out").open(encoding="utf-8", errors="replace") as out,
          path.with_suffix(".err").open(encoding="utf-8", errors="replace") as err):
        result = _Recorder(out, err)
        unittest.TestLoader().loadTestsFromNames(names).run(result)
        if result.records:
            result.capture(result.records[-1])
        path.write_text(json.dumps(result.records), encoding="utf-8")


def _index(names, records):
    reports = {name: [] for name in names}
    missing = set(names)
    blocked = set()
    for record in records:
        if not record["events"]:
            raise ValueError(f"No outcome for {record['name']}")
        if "fixture" in record:
            phase, _, scope = record["fixture"].partition(" (")
            affected = [name for name in names if name.startswith(scope.removesuffix(")") + ".")]
            if phase.startswith("setUp"):
                blocked.update(affected)
                name = affected[0]
            else:
                name = affected[-1]
        else:
            name = record["name"]
            if name not in missing:
                raise ValueError(f"Unexpected worker result for {name}: {record['events']}")
            missing.remove(name)
        reports[name].append(record)
    if missing - blocked:
        raise ValueError(f"Worker omitted tests: {sorted(missing - blocked)}")
    return reports


def _run_workers(names):
    reports = {}
    children = []
    with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
        if os.name == "nt":
            from workers import kernel
            import ctypes

            job = kernel.CreateJobObjectW(None, None)
            if not job:
                raise ctypes.WinError()
            stack.callback(kernel.CloseHandle, job)

        def stop():
            if os.name == "nt":
                kernel.TerminateJobObject(job, 1)
            for child, _, _ in children:
                if child.poll() is None:
                    child.kill()
                child.wait()

        atexit.register(stop)
        stack.callback(atexit.unregister, stop)
        stack.callback(stop)
        for index, group in enumerate(_buckets(names)):
            path = Path(folder) / f"{index}.json"
            env = dict(os.environ, POE_PARALLEL_WORKER="1", PYTHONUTF8="1")
            with path.with_suffix(".out").open("wb") as out, path.with_suffix(".err").open("wb") as err:
                child = subprocess.Popen([sys.executable, "-B", "-m", "parallel_unittest", path, *group],
                                         env=env, stdout=out, stderr=err)
                children.append((child, path, group))
                if os.name == "nt" and not kernel.AssignProcessToJobObject(job, child._handle):
                    raise ctypes.WinError()
        for child, path, group in children:
            try:
                if child.wait():
                    raise RuntimeError(f"Worker exited with code {child.returncode}")
                reports.update(_index(group, json.loads(path.read_text(encoding="utf-8"))))
            except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError) as error:
                reports.update((name, []) for name in group)
                reports[group[0]].append(dict(
                    fixture=f"parallel worker ({group[0]})", events=[("error", str(error), None)],
                    stdout=path.with_suffix(".out").read_text(encoding="utf-8", errors="replace"),
                    stderr=path.with_suffix(".err").read_text(encoding="utf-8", errors="replace")))
    return reports


class _RemoteSubTest(unittest.case._SubTest):
    def _subDescription(self):
        return self._message


def _replay(result, test, record):
    fixture = "fixture" in record
    if fixture:
        test = unittest.suite._ErrorHolder(record["fixture"])
    else:
        result.startTest(test)
    try:
        sys.stdout.write(record["stdout"])
        sys.stdout.flush()
        sys.stderr.write(record["stderr"])
        sys.stderr.flush()
        for kind, detail, sub in record["events"]:
            target = _RemoteSubTest(test, sub, {}) if sub else test
            if kind == "ok":
                result.addSuccess(test)
            elif kind == "skipped":
                result.addSkip(target, detail)
            elif kind == "unexpectedSuccess":
                result.addUnexpectedSuccess(test)
            else:
                # Tracebacks can't cross a process boundary. Preserve the worker's
                # exact unittest formatting while letting the runner report status.
                exc = test.failureException if kind == "failure" else RuntimeError
                err = exc, exc(detail), None
                if sub:
                    result.addSubTest(test, target, err)
                elif kind == "expectedFailure":
                    result.addExpectedFailure(test, err)
                elif kind == "failure":
                    result.addFailure(test, err)
                else:
                    result.addError(test, err)
                entries = {"failure": result.failures, "error": result.errors,
                           "expectedFailure": result.expectedFailures}[kind]
                entries[-1] = (target, detail)
            if result.shouldStop:
                break
        if record.get("elapsed") is not None and hasattr(result, "addDuration"):
            result.addDuration(test, record["elapsed"])
    finally:
        if not fixture:
            result.stopTest(test)


def _cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _cases(test)
        else:
            yield test


_pending = weakref.WeakValueDictionary()


class _ParallelModuleSuite(unittest.TestSuite):
    reports = None

    def run(self, result, debug=False):
        if self.reports is None:
            suites = list(_pending.values())
            _pending.clear()
            if debug or len(suites) < 2 or not any(self is suite for suite in suites):
                return super().run(result, debug)
            if result.shouldStop:
                return result
            names = [test.id() for suite in suites for test in _cases(suite)]
            reports = _run_workers(names)
            for suite in suites:
                suite.reports = reports
        for test in _cases(self):
            for record in self.reports[test.id()]:
                if result.shouldStop:
                    return result
                _replay(result, test, record)
        return result


def wrap_module(name, standard_tests):
    if name == "__main__" or os.environ.get("POE_PARALLEL_WORKER") == "1" or not standard_tests.countTestCases():
        return standard_tests
    suite = _ParallelModuleSuite(standard_tests)
    _pending[name] = suite
    return suite


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), sys.argv[2:])
