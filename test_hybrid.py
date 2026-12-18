import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import parallel_unittest
from build_profile import validate
from build_session import Copy, activate, revision, selection_for
from suite_runtime import shared_cli_run
from test_build_profile import PROFILES

FIXTURES = Path("fixtures")
SAVE = FIXTURES / "stormweaver.xml"
STORM, DEADEYE, INFERNALIST, BLOOD_MAGE = PROFILES


class HybridComparison(unittest.TestCase):
    def compare(self, build, profile, item="belt", **state):
        copy = Copy((FIXTURES / f"{item}.txt").read_text(encoding="utf-8"),
                    validate(profile), state, None, False, revision(build))
        with patch("tradeoff.ask_codex") as ask:
            result = copy.compare(build, shared_cli_run)
            ask.assert_not_called()
        for swap in result["comparisons"]:
            verdict = swap["judgement"]
            print(result["skill"], swap["slot_id"], verdict["grade"], verdict["stage"],
                  verdict["score"], verdict["reason_id"])
            self.assertIsInstance(result["profile"], str)
            self.assertIn("tooltip", result)
            self.assertIn("unmet_requirements", swap)
            self.assertNotIn("Ember Fusillade", json.dumps(swap["explanation_request"]))
        return result["comparisons"]

    def test_contract_examples_validate(self):
        for profile in (STORM, DEADEYE, INFERNALIST, BLOOD_MAGE):
            self.assertEqual(validate(profile), profile)

    def test_alternate_skill_drives_activation_and_swap_until_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            build = Path(folder) / "storm.xml"
            original = SAVE.read_bytes()
            build.write_bytes(original)
            draft = STORM | {"skill": "Ice Nova", "damage": ["cold"]}
            run = shared_cli_run
            with patch("build_profile.profile_path", return_value=build.with_suffix(".json")):
                profile, selection = activate(build, draft, run)
            main, = [s for s in selection["skills"] if s["main"]]
            self.assertEqual(main["name"], "Ice Nova")
            self.assertEqual(main["delivery"], ["spell"])
            self.assertEqual(main["damage"], ["cold", "lightning"])
            self.assertAlmostEqual(selection["stats"]["CombinedDPS"], 417.08, places=2)

            staff = "Item Class: Staves\nRarity: Normal\nVoltaic Staff\n--------"
            result = Copy(staff, profile, {}, None, False, revision(build)).compare(build, run)
            self.assertEqual(result["skill"], "Ice Nova")
            swap, = result["comparisons"]
            self.assertEqual(swap["before"], selection["stats"])
            self.assertNotEqual(swap["before"]["CombinedDPS"], swap["after"]["CombinedDPS"])
            damage = next(f for f in swap["judgement"]["facts"] if f["id"] == "damage")
            for side in ("before", "after"):
                self.assertEqual(damage[side], swap[side]["CombinedDPS"])
            self.assertEqual(build.read_bytes(), original)

            tree = ET.parse(build)
            tree.find(".//Gem[@nameSpec='Ice Nova']").set("enabled", "false")
            tree.write(build, encoding="utf-8")
            with self.assertRaises(ValueError):
                selection_for(build, run, skill="Ice Nova")
            swap, = self.compare(build, profile)
            self.assertEqual(swap["judgement"]["reason_id"], "selection")
            self.assertEqual(swap["verdict"], "upgrade")

    def test_saved_and_reduced_regen_with_no_model(self):
        swap, = self.compare(SAVE, STORM)
        verdict = swap["judgement"]
        self.assertEqual(verdict["grade"], "upgrade")
        self.assertAlmostEqual(verdict["score"], 0.04939, places=5)
        self.assertEqual(verdict["confidence"], "limited")
        self.assertEqual(swap["after"]["SpiritUnreserved"], -29)
        self.assertIn("Spirit", str(verdict["warnings"]))
        self.assertIn("-60%", str(verdict["warnings"]))
        print("Belt warnings", *verdict["warnings"])
        with tempfile.TemporaryDirectory() as folder:
            build = Path(folder) / "low.xml"
            build.write_bytes(SAVE.read_bytes().replace(b"66% increased Mana Regeneration Rate", b""))
            swap, = self.compare(build, STORM, level=96, stage="mid", age=40)
            self.assertEqual(swap["judgement"]["grade"], "downgrade")
            self.assertEqual(swap["judgement"]["stage_source"], "area")

    def test_minion_metric_and_uncertain_rotation_or_quality(self):
        self.check_metric("rhoa", "Ranger", "Deadeye", "Rhoa Mount", "minion", "minion", "ring", None)

    def test_pathfinder_uncertain_rotation(self):
        self.check_metric("pathfinder", "Ranger", "Pathfinder", "Gas Arrow", "attack", "full", "upgrade", "range")

    def test_lich_uncertain_quality(self):
        self.check_metric("lich", "Witch", "Lich", "Essence Drain", "spell", "player", "focus", "quality")

    def check_metric(self, fixture, base, asc, skill, delivery, metric, item, issue):
        with self.subTest(build=fixture):
            profile = STORM | {"character": {"class": base, "ascendancy": asc},
                               "skill": skill, "delivery": [delivery], "damage": ["chaos"],
                               "metric": metric, "protected_skills": [],
                               "mana": DEADEYE["mana"] if issue else None}
            swaps = self.compare(FIXTURES / f"{fixture}.pob", profile, item, stage="maps")
            for swap in swaps:
                verdict = swap["judgement"]
                if issue:
                    self.assertEqual((verdict["grade"], verdict["reason_id"]), ("review", issue))
                else:
                    self.assertEqual(verdict["metric_key"], "MinionCombinedDPS")
                    damage = next(f for f in verdict["facts"] if f["id"] == "damage")
                    self.assertAlmostEqual(damage["before"], 179.07, places=2)
                    self.assertEqual(damage["before"], damage["after"])

    def test_conflicting_live_level_and_new_dexterity_deficit(self):
        with tempfile.TemporaryDirectory() as folder:
            build = Path(folder) / "dex.xml"
            build.write_bytes(SAVE.read_bytes().replace(b"+12 to Strength", b"+21 to Dexterity"))
            swap, = self.compare(build, STORM)
            self.assertEqual(swap["judgement"]["grade"], "unusable")
            self.assertIn("Freezing Mark", str(swap["judgement"]["facts"]))
        for swap in self.compare(SAVE, STORM, "ring", level=60):
            self.assertEqual(swap["verdict"], "unusable")
            self.assertEqual(swap["judgement"]["grade"], "review")

    def test_both_deadeye_ring_caps(self):
        swaps = self.compare(FIXTURES / "deadeye.xml", DEADEYE, "ring")
        self.assertEqual({s["slot_id"]: s["judgement"]["grade"] for s in swaps},
                         {"Ring 1": "downgrade", "Ring 2": "downgrade"})

    def test_active_weapon_lock_beats_bow_damage(self):
        swaps = self.compare(FIXTURES / "deadeye.xml", DEADEYE | {"locked_slots": ["Weapon 1"]}, "upgrade")
        bow = next(s for s in swaps if s["slot_id"] == "Weapon 1")
        self.assertEqual(bow["judgement"]["grade"], "downgrade")
        self.assertEqual(bow["judgement"]["reason_id"], "lock_0")

    def test_live_level_conflict_does_not_cancel_attribute_failure(self):
        swap, = self.compare(SAVE, STORM, "armour", level=90)
        self.assertEqual(swap["judgement"]["grade"], "unusable")
        self.assertEqual(swap["judgement"]["stage"], "endgame")

    def test_mismatched_save_cannot_use_other_build_locks(self):
        swap, = self.compare(SAVE, DEADEYE | {"locked_slots": ["Belt"]})
        self.assertEqual(swap["judgement"]["grade"], "review")
        self.assertEqual(swap["verdict"], "upgrade")

    def test_changed_file_rejected_before_calculation(self):
        with tempfile.TemporaryDirectory() as folder:
            save = Path(folder) / "changed.xml"
            save.write_bytes(SAVE.read_bytes())
            copy = Copy("unread", STORM, {}, None, False, revision(save))
            save.write_bytes(b"changed")
            run = Mock()
            with self.assertRaisesRegex(ValueError, "Save changed"):
                copy.compare(save, run)
            run.assert_not_called()


def load_tests(loader, standard_tests, pattern):
    return parallel_unittest.wrap_module(__name__, standard_tests)
