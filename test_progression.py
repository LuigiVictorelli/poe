from datetime import datetime
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import parallel_unittest
from progression import Tracker, _open_shared, _registry, choose_stage


class StageTest(unittest.TestCase):
    def test_all_character_levels_and_no_evidence(self):
        for stage, levels in (("early", range(1, 32)), ("mid", range(32, 54)),
                              ("transition", range(54, 65)), ("maps", range(65, 85)),
                              ("endgame", range(85, 101))):
            for level in levels:
                self.assertEqual(choose_stage(None, {}, None, level), (stage, "saved_level"))
                self.assertEqual(choose_stage(None, {"level": level}, "pinnacle", 1), (stage, "live_level"))
        for invalid in (None, 0, 101, -1, True, "34"):
            self.assertEqual(choose_stage(None, {"level": invalid}, None, invalid), (None, "unknown"))

    def test_source_priority_and_reset(self):
        state = dict(level=96, stage="mid")
        self.assertEqual(choose_stage("maps", state, "transition", 2), ("maps", "override"))
        self.assertEqual(choose_stage(None, state, "transition", 2), ("mid", "area"))
        self.assertEqual(choose_stage(None, dict(state, age=1800), "transition", 2),
                         ("endgame", "live_level"))
        self.assertEqual(choose_stage("maps", dict(state, reset=True), "transition", 2),
                         ("transition", "fallback"))
        self.assertEqual(choose_stage(None, dict(state, unavailable=True), None, 2), ("early", "saved_level"))


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Client.txt"
        self.wall = datetime(2026, 12, 17, 15, 0).timestamp()
        self.clock = 10000
        self.enterContext(patch("progression.time", side_effect=lambda: self.wall))
        self.enterContext(patch("progression.monotonic", side_effect=lambda: self.clock))
        self.tracker = self.bind()

    def bind(self):
        return Tracker(self.path, "Éx.ample", ("Sorceress", "Stormweaver"), 35776)

    def stamp(self, age=0):
        return datetime.fromtimestamp(self.wall - age).strftime("%Y/%m/%d %H:%M:%S")

    def info(self, text, age=0):
        return f"{self.stamp(age)} 560398640 3Ef23181 [INFO Client 35776] {text}"

    def level(self, level=34, age=0, name="Éx.ample", label="Stormweaver"):
        return self.info(f": {name} ({label}) is now level {level}", age)

    def area(self, area="G3_1", level=35, age=0):
        return (f"{self.stamp(age)} 561063156 2caa05ff [DEBUG Client 35776] "
                f'Generating level {level} area "{area}" with seed 42')

    def append(self, *lines):
        with self.path.open("ab") as stream:
            for line in lines:
                stream.write(line.encode() + b"\r\n")

    def test_pinned_area_registry_and_generated_levels(self):
        self.assertEqual(len(_registry()), 543)
        for stage, level, ids in (
            ("early", 80, ["G1_1", "G2_3a", "Abyss_Intro", "ExpeditionSubArea_Kalguur_Act2"]),
            ("mid", 1, ["G3_1", "G4_4_1", "Conquerors_Ziggurat", "ExpeditionSubArea_Kalguur_Act4"]),
            ("transition", 25, ["G5_1", "G6_1"]),
            ("maps", 78, ["MapRustbowl", "ExpeditionLogBook_Tundra", "Conquerors_Castle_Ezomyte"]),
            ("endgame", 79, ["MapRustbowl", "Conquerors_Ziggurat_Endgame"]),
            ("pinnacle", 74, ["MapUberBoss_Monolith", "BreachDomain_01", "Abyss_Pinnacle"]),
        ):
            for area in ids:
                with self.subTest(area=area, level=level):
                    self.append(self.area(area, level))
                    state = self.tracker.poll()
                    self.assertEqual((state["stage"], state["area"], state["level"]), (stage, area, None))

    def test_revisit_hubs_hold_combat_until_monotonic_expiry(self):
        self.append(self.level(96, age=1799), self.area(age=1798))
        before = self.tracker.poll()
        for hub in ("G3_town", "G4_WorldMap", "HideoutCave", "MapHideoutShoreline_Claimable",
                    "PlayerAtlasHideoutInert", "Conquerors_TownMapKarui", "Sanctum_1_Foyer_1",
                    "IncursionHubEndgame", "CurrentTown", "PersonalHideout", "GuildHideout__",
                    "Abyss_Hub", "MapLeaguePortal", "MapVoidReliquary", "Conquerors_Endgame_Recruit",
                    "G2_13", "G3_10", "G3_10_Airlock", "G4_4_3"):
            with self.subTest(hub=hub):
                self.append(self.area(hub, 44), self.level(99, name="Party"))
                self.assertEqual(self.tracker.poll(), dict(before, area=hub))
        self.assertEqual(before, dict(level=96, area="G3_1", stage="mid", age=1798,
                                      reset=False, unavailable=False))
        self.wall -= 3600
        self.clock += 2
        expired = self.tracker.poll()
        self.assertIsNone(expired["stage"])
        self.assertEqual(expired["age"], 1801)
        self.assertEqual(choose_stage(None, expired, "maps", 34), ("endgame", "live_level"))

    def test_unknown_and_noncombat_clear_previous_evidence(self):
        for area in ("G3_999", "g3_1", "Unknown_town", "Sanctum_missing", "IncursionTemplePresent"):
            self.append(self.area(), self.area(area))
            state = self.tracker.poll()
            self.assertIsNone(state["stage"])
            if area != "IncursionTemplePresent":
                self.assertIsNone(state["area"])
            self.assertEqual(choose_stage(None, state, "transition", 34), ("transition", "fallback"))

    def test_only_exact_system_events_for_bound_name_and_process(self):
        level, area = self.level(), self.area()
        self.append(self.level(0), self.level(101), self.level(name="ÉxXample"), self.level(name="éx.ample"),
                    self.level(name="Éx.ampleTwo"), self.level(name="#Player: Éx.ample"),
                    level.replace("35776", "123"), area.replace("35776", "123"),
                    level.replace("560398640", "12a"), level.replace("3Ef23181", "x"),
                    level.replace("INFO", "DEBUG"), area.replace("DEBUG", "INFO"),
                    level.replace("is now level", "ist jetzt Stufe"), level + " ", area + "!",
                    self.info("@From Player: " + level), area.replace("Generating", "#Player: Generating"),
                    area.replace("seed 42", "seed -1"), self.area("G3_é"), self.area("G3_1", "1.0"),
                    level.replace("12/17", "02/30"), level.replace("15:00", "25:00"))
        self.assertEqual(self.tracker.poll(), dict(level=None, area=None, stage=None, age=None,
                                                   reset=False, unavailable=False))
        self.append(self.level(33, label="Sorceress"), self.level(), self.level(),
                    self.info("Connecting to instance server at example"), self.level(name="Party", label="Witch"))
        self.assertEqual(self.tracker.poll()["level"], 34)

    def test_future_out_of_order_and_old_bootstrap_records(self):
        self.append(self.level(96, age=1801), self.area(age=1801), self.level(100, age=-2))
        self.assertIsNone(self.tracker.poll()["level"])
        self.assertIsNone(self.tracker.poll()["stage"])
        self.append(self.level(34, age=6), self.area("G1_1", age=7), self.level(33, age=8))
        self.assertEqual(self.tracker.poll()["level"], 34)
        self.assertIsNone(self.tracker.poll()["stage"])
        self.append(self.area("G1_1"), self.area(), self.area("MapRustbowl", 80))
        self.assertEqual(self.tracker.poll()["stage"], "endgame")

    def test_latest_reset_during_bootstrap_and_reconfirmation_on_tail(self):
        for boundary in (self.stamp() + " ***** LOG FILE OPENING *****",
                         self.info("Abnormal disconnect: example"), self.area("CharacterSelect"),
                         self.area("G_login"), self.level(33), self.level(label="Witch")):
            with self.subTest(boundary=boundary):
                self.path.write_bytes(b"")
                self.append(self.level(), self.area(), boundary, self.area("G1_1"))
                tracker = self.bind()
                self.assertEqual(tracker.poll(), dict(level=None, area="G1_1", stage="early", age=0,
                                                      reset=False, unavailable=False))
                self.append(self.level(), boundary, self.level(40), self.area())
                for _ in range(2):
                    self.assertEqual(tracker.poll(), dict(level=None, area=None, stage=None, age=None,
                                                          reset=True, unavailable=False))
                self.assertEqual(self.bind().poll()["level"], 40)

    def test_bootstrap_window_skips_only_partial_first_record(self):
        first = (self.level() + "\n").encode()
        tail = first + b" " * (256 * 1024 - len(first) - 1) + b"\n"
        self.path.write_bytes(b"chat " + tail)
        self.assertIsNone(self.bind().poll()["level"])
        self.path.write_bytes(b"chat\n" + tail)
        self.assertEqual(self.bind().poll()["level"], 34)

    def test_incomplete_utf8_and_crlf_wait_on_disk(self):
        data = self.level().encode()
        cut = data.index("É".encode()) + 1
        self.path.write_bytes(data[:cut])
        self.assertIsNone(self.tracker.poll()["level"])
        with self.path.open("ab") as writer:
            writer.write(data[cut:] + b"\r")
            writer.flush()
            self.assertIsNone(self.tracker.poll()["level"])
            writer.write(b"\n")
            writer.flush()
            self.assertEqual(self.tracker.poll()["level"], 34)

    def test_rotation_truncation_and_shared_delete(self):
        self.append(self.level(), self.area())
        self.assertEqual(self.tracker.poll()["level"], 34)
        with open(self.path, "rb", opener=_open_shared):
            self.append(self.level(35))
            self.path.rename(self.path.with_suffix(".old"))
        self.append(self.level(40), self.area(), self.area())
        self.assertTrue(self.tracker.poll()["reset"])
        tracker = self.bind()
        self.assertEqual(tracker.poll()["level"], 40)
        self.path.write_bytes(b"")
        self.assertTrue(tracker.poll()["reset"])

    def test_truncated_and_regrown_between_polls(self):
        self.append(self.level())
        self.assertEqual(self.tracker.poll()["level"], 34)
        self.path.write_bytes(b"")
        self.append(self.level(35), self.area())
        self.assertEqual(self.tracker.poll(), dict(level=None, area=None, stage=None, age=None,
                                                   reset=True, unavailable=False))

    def test_partial_first_line_spanning_polls_and_old_process_are_ignored(self):
        self.path.write_bytes(b"x" * (256 * 1024 + 10))
        self.assertIsNone(self.tracker.poll()["level"])
        self.append(self.level(), self.area().replace("35776", "35777"))
        self.assertIsNone(self.tracker.poll()["level"])
        self.assertIsNone(self.tracker.poll()["stage"])
        other = Tracker(self.path, "Éx.ample", ("Stormweaver",), 35777)
        self.assertEqual(other.poll()["stage"], "mid")
        self.assertIsNone(other.poll()["level"])

    def test_unavailable_clears_evidence_and_retries_with_backoff(self):
        self.append(self.level(), self.area())
        self.assertEqual(self.tracker.poll()["level"], 34)
        moved = self.path.rename(self.path.with_suffix(".old"))
        unavailable = dict(level=None, area=None, stage=None, age=None, reset=False, unavailable=True)
        self.assertEqual(self.tracker.poll(), unavailable)
        self.clock += 1
        self.assertEqual(self.tracker.poll(), unavailable)
        moved.rename(self.path)
        self.append(self.level(35))
        self.clock += 1
        self.assertEqual(self.tracker.poll(), unavailable)
        self.clock += 1
        self.assertEqual(self.tracker.poll(), dict(unavailable, level=35, age=0, unavailable=False))


def load_tests(loader, standard_tests, pattern):
    return parallel_unittest.wrap_module(__name__, standard_tests)
