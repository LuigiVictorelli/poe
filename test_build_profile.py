from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import build_profile as bp


DOC = Path(__file__).with_name("docs") / "gear-evaluation-contract.md"
SCHEMA, *PROFILES = map(json.loads, re.findall(r"^```json\n(.*?)\n```$", DOC.read_text(encoding="utf-8"), re.M | re.S))
FIRST = PROFILES[0]


def selection():
    return {
        "class": "Sorceress", "ascendancy": "Stormweaver", "level": 34,
        "weapon_set": 1, "sets": [1, 2],
        "skills": [
            {"name": "Ember Fusillade", "aliases": ["Ember Gem"], "effect": "Ember", "main": True,
             "group": 2, "set": 1, "count": 1},
            {"name": "Arctic Armour", "aliases": ["Freezing Armour"], "effect": "Arctic", "main": False,
             "group": 3, "set": 1, "count": 1},
        ],
        "slots": {"Weapon 1": "12", "Weapon 2": None, "Ring 1": "17", "Ring 2": None},
        "stats": {"CombinedDPS": 150, "SpiritUnreserved": -29, "ManaCost": 10, "ManaPerSecondCost": 23.375,
                  "LifeCost": 0, "LifePerSecondCost": 0, "LifeUnreserved": 495, "EnergyShield": 10},
        "penalty": -60,
    }


class ProfileTest(unittest.TestCase):
    def test_contract_schema_and_examples(self):
        self.assertEqual(json.loads(bp.SCHEMA_PATH.read_text(encoding="utf-8")), SCHEMA)
        known = SCHEMA["$defs"]["character"]["oneOf"][0]["oneOf"]
        roster = {row["properties"]["class"]["const"]: tuple(row["properties"]["ascendancy"]["enum"][1:])
                  for row in known}
        self.assertEqual(bp.ROSTER, roster)
        self.assertEqual(len(PROFILES), 4)
        for profile in PROFILES:
            self.assertEqual(bp.validate(profile), profile)

    def test_contract_rejections_report_the_field(self):
        for field, value in (
            ("version", 2), ("version", True), ("character", {"class": "Witch", "ascendancy": "Deadeye"}),
            ("mana", {"mode": "burst", "keep": 0}),
            ("life", {"mode": "regen", "keep": 20, "seconds": 3}),
            ("spare_spirit", -1), ("delivery", []), ("defences", ["life", "life"]),
            ("locked_slots", ["Rign 1"]), ("limits", {**FIRST["limits"], "chaos": 91}),
            ("client_path", "private"), ("token", "private"), ("api_key", "private"),
            ("skill", "sk-" + "x" * 24), ("skill", r"C:\Builds\profile.xml"),
            ("protected_skills", ["Bearer " + "x" * 32]), ("skill", "bad\x1bname"), ("skill", "\ud800"),
            ("skill", " padded "), ("protected_skills", ["a"] * 17),
            ("character", {"custom_class": "witch", "custom_ascendancy": "DEADEYE"}),
            ("character", {"custom_class": "New", "custom_ascendancy": "Lich"}),
            ("protected_skills", ["fôo", "FO\u0302O"]), ("protected_skills", ["EMBER FUSILLADE"]),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                bp.validate({**FIRST, field: value})
        incomplete = FIRST.copy()
        del incomplete["mana"]
        with self.assertRaisesRegex(ValueError, "mana"):
            bp.validate(incomplete)

    def test_slot_identity_for_all_three_sets(self):
        for number in (1, 2, 3):
            for hand_set, suffix in enumerate(("", " Swap", " Set 3"), 1):
                locks = ["Weapon 1" + suffix, "Weapon 2" + suffix, "Ring 3"]
                profile = {**FIRST, "weapon_set": number, "locked_slots": locks}
                if number == hand_set:
                    self.assertEqual(bp.validate(profile), profile)
                else:
                    with self.assertRaisesRegex(ValueError, "locked_slots"):
                        bp.validate(profile)

    def test_normalization_does_not_modify_draft(self):
        pairs = {"custom_class": "wITCH", "custom_ascendancy": "abyssal LICH"}
        profile = {**FIRST, "character": pairs, "skill": "Re\u0301serve"}
        normalized = bp.validate(profile)
        self.assertEqual(normalized["character"], {"class": "Witch", "ascendancy": "Abyssal Lich"})
        self.assertEqual(normalized["skill"], "Réserve")
        normalized["protected_skills"].clear()
        self.assertEqual(profile["skill"], "Re\u0301serve")
        self.assertEqual(profile["protected_skills"], ["Arctic Armour"])

    def test_unknown_and_unascended_pairs(self):
        for base, asc, saved in (("New", "New Ascendancy", "new ASCENDANCY"), ("Witch", "New", "New"),
                                 ("Witch", None, "None"), ("New", None, None)):
            profile = bp.validate({**FIRST, "character": {"custom_class": base, "custom_ascendancy": asc}})
            active = {**selection(), "class": base, "ascendancy": saved}
            bp.check_selection(profile, active)

    def test_unique_english_aliases_and_occupancy(self):
        active = selection()
        original = deepcopy(active)
        profile = {**FIRST, "skill": "EMBER GEM", "protected_skills": ["freezing armour"],
                   "locked_slots": ["Ring 2", "Weapon 2"]}
        self.assertIsNone(bp.check_selection(profile, active))
        self.assertEqual(original, active)
        for patch in ({"class": "Witch"}, {"ascendancy": None}, {"weapon_set": 2}, {"sets": [2]},
                      {"slots": {"Weapon 2": None}}, {"skills": active["skills"][:1]}):
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, bp.UPDATE_SAVE):
                bp.check_selection(profile, {**active, **patch})
        with self.assertRaisesRegex(ValueError, "Ring 3"):
            bp.check_selection({**profile, "locked_slots": ["Ring 3"]}, active)

    def test_main_marker_selects_one_of_three_ice_shots_in_any_order(self):
        active = {**selection(), **PROFILES[1]["character"]}
        active["skills"] = [{**active["skills"][0], "name": "Ice Shot", "main": group == 1, "group": group}
                            for group in (10, 1, 3)]
        bp.check_selection(PROFILES[1], active)
        active["skills"][0]["main"] = True
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            bp.check_selection(PROFILES[1], active)

    def test_main_mismatch_ambiguous_and_duplicate_protection(self):
        active = selection()
        with self.assertRaisesRegex(ValueError, "main skill"):
            bp.check_selection({**FIRST, "skill": "Arctic Armour"}, active)
        for names in (["Ember Gem"], ["Freezing Armour", "Arctic Armour"]):
            with self.assertRaisesRegex(ValueError, "protected_skills"):
                bp.check_selection({**FIRST, "protected_skills": names}, active)
        active["skills"].append({**active["skills"][1], "group": 4, "set": 2})
        bp.check_selection(FIRST, active)
        active["skills"][-1]["set"] = 1
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            bp.check_selection(FIRST, active)


class ProfileFilesTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.path = self.directory / "profile.json"

    def test_path_tracks_the_save_path_only(self):
        save = self.directory / "Méthode.xml"
        key = hashlib.sha256(os.path.normcase(os.path.realpath(save)).encode("utf-8")).hexdigest()
        with patch.dict(os.environ, LOCALAPPDATA=str(self.directory)):
            expected = self.directory / "poe" / "profiles" / key / "build_profile.json"
            self.assertEqual(bp.profile_path(save), expected)
            save.write_text("changed")
            self.assertEqual(bp.profile_path(save), expected)
            self.assertNotEqual(bp.profile_path(save.with_name("moved.xml")), expected)

    def test_import_limits_and_json(self):
        raw = json.dumps(FIRST).encode()
        exact = raw.ljust(65536)
        self.path.write_bytes(exact)
        self.assertEqual(bp.load_profile(self.path), FIRST)
        for invalid in (exact + b" ", raw + raw, b"\xff", b"[]", b"[" * 5000, b"{}",
                        raw.replace(b'"mode":', b'"mode":"burst","mode":'),
                        raw.replace(b'"speed_pct": null', b'"speed_pct": NaN'),
                        raw.replace(b'"speed_pct": null', b'"speed_pct": Infinity'),
                        raw.replace(b'"speed_pct": null', b'"speed_pct": -1e999')):
            self.path.write_bytes(invalid)
            with self.assertRaises(ValueError):
                bp.load_profile(self.path)

    def test_replace_validated_file_or_retain_previous_profile(self):
        file = self.directory / "nested" / "build_profile.json"
        bp.save_profile(file, FIRST)
        original = file.read_bytes()
        for target in ("os.fsync", "os.replace"):
            with patch(target, side_effect=OSError), self.assertRaises(OSError):
                bp.save_profile(file, PROFILES[1])
            self.assertEqual(file.read_bytes(), original)
            self.assertEqual(list(file.parent.iterdir()), [file])
        with self.assertRaises(ValueError):
            bp.save_profile(file, {**PROFILES[1], "local_settings": {}})
        self.assertEqual(file.read_bytes(), original)
        bp.save_profile(file, PROFILES[1])
        self.assertEqual(bp.load_profile(file), PROFILES[1])
