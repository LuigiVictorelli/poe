from copy import deepcopy
import unittest

import build_profile as bp
import questionnaire as q
from test_build_profile import FIRST, PROFILES, SCHEMA, selection


class QuestionnaireTest(unittest.TestCase):
    def setUp(self):
        self.active = selection()
        self.draft = q.Draft(self.active)

    def test_choices_match_v1(self):
        fields = SCHEMA["properties"]
        for name, options in (("delivery", q.DELIVERY), ("damage", q.DAMAGE),
                              ("defences", q.LAYERS), ("craft", q.CRAFT)):
            self.assertEqual(fields[name]["items"]["enum"], list(options))
        for name, options in (("metric", q.METRICS), ("fallback_stage", q.STAGES), ("focus", q.FOCUS)):
            self.assertEqual(fields[name]["enum"], list(options))
        self.assertEqual(list(q.SLOTS), SCHEMA["$defs"]["shared_slot"]["enum"])
        self.assertEqual(list(q.HITS), list(fields["limits"]["properties"]["max_hit"]["properties"]))
        costs = SCHEMA["$defs"]["cost"]["oneOf"][1]["properties"]
        self.assertEqual(list(q.COSTS), ["none", *costs["mode"]["enum"]])
        self.assertEqual(list(q.SOURCES), costs["source"]["enum"])
        self.assertEqual(q.display("es"), "Energy Shield")
        self.assertEqual(q.display("dot"), "Damage over time")

    def test_setup_from_active_build(self):
        draft = self.draft
        self.assertFalse(draft.dirty)
        self.assertEqual(draft.answers(1)["character"], FIRST["character"])
        self.assertEqual(draft.skill, FIRST["skill"])
        self.assertEqual(draft.values["weapon_set"], 1)
        with self.assertRaisesRegex(q.AnswerError, "at least one"):
            draft.answers(2)
        draft.toggle("delivery", "spell")
        draft.toggle("damage", "fire")
        self.assertEqual(draft.answers(3)["metric"], "player")
        self.assertEqual(draft.answers(4), {"spare_spirit": 0, "protected_skills": [], "locked_slots": []})
        draft.toggle("protected_skills", "Arctic Armour")
        with self.assertRaisesRegex(q.AnswerError, "Mana"):
            draft.answers(5)
        draft.change("mana", "regen")
        self.assertEqual(draft.answers(5), {"mana": {"mode": "regen", "keep": 0}, "life": None})
        with self.assertRaisesRegex(q.AnswerError, "defence"):
            draft.answers(6)
        draft.toggle("defences", "life")
        draft.toggle("defences", "es")
        self.assertTrue(draft.dirty)
        profile = bp.validate(draft.profile())
        self.assertEqual(profile, {**FIRST, "fallback_stage": None, "craft": []})
        self.assertIsNone(bp.check_selection(profile, self.active))
        self.assertEqual(self.active, selection())

    def test_examples_round_trip_on_edit_or_import_without_changing_original(self):
        for original in PROFILES:
            before = deepcopy(original)
            for imported in (False, True):
                draft = q.Draft(self.active, original, review=imported)
                self.assertEqual(draft.dirty, imported)
                profile = draft.profile()
                self.assertEqual(profile, original)
                self.assertEqual(len(list(q.review_sections(draft))), 7)
                draft.toggle("defences", "life")
                draft.change("mana", "regen")
                draft.change("crafting", False)
                self.assertEqual(original, before)
                self.assertEqual(profile, before)

    def test_editor_keeps_unlisted_skill_visible_and_only_prompts_for_real_changes(self):
        draft = q.setup(self.active, {**FIRST, "skill": "Old name"})
        for _ in range(2):
            form = q.form_data(draft)
            self.assertEqual(form["values"]["skill"], "Old name")
            self.assertIn("Old name", form["skills"])
            self.assertFalse(form["dirty"])
        draft.change("focus", "speed")
        self.assertTrue(q.form_data(draft)["dirty"])

    def test_character_branches_and_unicode(self):
        draft = self.draft
        draft.change("class", "Witch")
        self.assertIsNone(draft.values["ascendancy"])
        draft.change("ascendancy", "Abyssal Lich")
        self.assertEqual(draft.answers(1)["character"], {"class": "Witch", "ascendancy": "Abyssal Lich"})
        draft.change("class", None)
        with self.assertRaises(q.AnswerError):
            draft.answers(1)
        draft.change("custom_class", "  New e\u0301  ")
        self.assertEqual(draft.answers(1)["character"], {"custom_class": "New é", "custom_ascendancy": None})
        draft.change("custom_ascendancy", " deadeye ")
        with self.assertRaisesRegex(q.AnswerError, "ascendancy"):
            draft.answers(1)
        draft.change("custom_class", " rAnGer ")
        self.assertEqual(draft.values["custom_ascendancy"], "")
        draft.change("custom_ascendancy", " deadeye ")
        self.assertEqual(draft.answers(1)["character"], PROFILES[1]["character"])
        draft.change("class", "Monk")
        self.assertEqual(draft.values["custom_class"], "")
        self.assertEqual(draft.values["custom_ascendancy"], "")
        self.assertIsNone(draft.answers(1)["character"]["ascendancy"])

    def test_skill_changes_recheck_protection_metric_and_costs(self):
        draft = q.Draft(self.active, FIRST)
        draft.change("metric", "hit")
        draft.change("skill", "Arctic Armour")
        self.assertEqual(draft.values["protected_skills"], [])
        self.assertEqual(draft.values["metric"], "player")
        self.assertIsNone(draft.values["life"])
        self.assertNotIn("mana_keep", draft.values)
        self.assertEqual(draft.action_stats, {})
        draft.change("skill", None)
        draft.change("other_skill", "  eMBER gem  ")
        self.assertEqual(draft.answers(2)["skill"], "Ember Gem")
        self.assertEqual(draft.values["life"], "none")
        draft.change("skill", "Ember Fusillade")
        self.assertEqual(draft.values["other_skill"], "")

    def test_set_change_clears_hands_and_rechecks_shared_slots_and_skills(self):
        self.active["sets"].append(3)
        self.active["slots"].update({"Weapon 1 Swap": "53", "Weapon 2 Set 3": None, "unknown": "7"})
        self.active["skills"].append({**self.active["skills"][0], "set": 2, "name": "Other set"})
        draft = q.Draft(self.active, {**FIRST, "locked_slots": ["Weapon 2", "Ring 1", "Ring 3"]})
        self.assertIn("Weapon 2", draft.slots)
        self.assertNotIn("Weapon 1 Swap", draft.slots)
        self.assertNotIn("unknown", draft.slots)
        draft.change("weapon_set", 2)
        self.assertEqual(draft.skill_names, ["Other set"])
        self.assertEqual(draft.skill, "Other set")
        self.assertIn("Weapon 1 Swap", draft.slots)
        self.assertEqual(draft.values["locked_slots"], ["Ring 1"])
        self.assertEqual(draft.values["protected_skills"], [])
        self.assertIsNone(draft.values["life"])
        draft.toggle("locked_slots", "Weapon 1 Swap")
        draft.change("weapon_set", 3)
        self.assertIn("Weapon 2 Set 3", draft.slots)
        self.assertEqual(draft.values["locked_slots"], ["Ring 1"])
        self.assertEqual(draft.skill, "")
        with self.assertRaises(q.AnswerError):
            draft.answers(2)

    def test_metric_suggestions_are_editable(self):
        for tags, expected in ((["spell", "dot"], "player"), (["minion"], "minion"),
                               (["companion"], "minion"), (["attack", "spell"], "full"),
                               (["trigger"], "full"), (["support"], "utility")):
            self.draft.change("delivery", tags)
            self.assertEqual(self.draft.answers(3)["metric"], expected)
            self.draft.change("metric", "hit")
            self.assertEqual(self.draft.answers(3)["metric"], "hit")
        self.assertEqual(self.draft.answers(2)["damage"], [])

    def test_protection_uses_only_unique_aliases_and_preserves_stale_import_for_review(self):
        first = self.active["skills"][1]
        self.active["skills"].append({**first, "aliases": [], "group": 7})
        draft = q.Draft(self.active, {**FIRST, "locked_slots": ["Ring 3"]}, review=True)
        choices, ambiguous = draft.protection_choices()
        self.assertEqual(choices, {"Freezing Armour": first})
        self.assertEqual(ambiguous, ["Arctic Armour"])
        self.assertNotIn("Ring 3", draft.slots)
        self.assertEqual(draft.answers(4)["locked_slots"], ["Ring 3"])
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            bp.check_selection(draft.profile(), self.active)
        draft.toggle("protected_skills", "Arctic Armour")
        draft.toggle("protected_skills", "Freezing Armour")
        draft.toggle("locked_slots", "Ring 3")
        bp.check_selection(draft.profile(), self.active)

    def test_spirit_and_locking_empty_slot(self):
        draft = self.draft
        draft.toggle("locked_slots", "Weapon 2")
        draft.change("spirit", "extra")
        for invalid in ("", "-1", "100001", "3.5"):
            draft.change("extra", invalid)
            with self.assertRaisesRegex(q.AnswerError, "100,000"):
                draft.answers(4)
        draft.change("extra", "30")
        self.assertEqual(draft.answers(4), {"protected_skills": [], "locked_slots": ["Weapon 2"], "spare_spirit": 30})
        draft.change("spirit", "report")
        self.assertEqual(draft.values["extra"], "")
        self.assertIsNone(draft.answers(4)["spare_spirit"])
        draft.change("protected_skills", [f"Skill {number}" for number in range(17)])
        with self.assertRaisesRegex(q.AnswerError, "16"):
            draft.answers(4)

    def test_unknown_cost_never_implies_no_spend(self):
        for stats in ({}, {"LifeCost": 0}, {"LifePerSecondCost": 0}, {"LifeCost": 0, "LifePerSecondCost": 2}):
            draft = q.Draft({**self.active, "stats": stats})
            self.assertIsNone(draft.values["life"])
            draft.change("mana", "none")
            with self.assertRaisesRegex(q.AnswerError, "Life"):
                draft.answers(5)

    def test_cost_branches_clear_hidden_values_and_require_source(self):
        draft = self.draft
        draft.change("mana", "burst")
        self.assertEqual(draft.answers(5)["mana"], {"mode": "burst", "seconds": 3, "keep": 0})
        draft.change("mana_seconds", "61")
        with self.assertRaisesRegex(q.AnswerError, "60"):
            draft.answers(5)
        draft.change("mana_keep", "100")
        draft.change("mana", "regen")
        self.assertNotIn("mana_seconds", draft.values)
        self.assertEqual(draft.answers(5)["mana"], {"mode": "regen", "keep": 100})
        draft.change("life", "conditional")
        with self.assertRaisesRegex(q.AnswerError, "source"):
            draft.answers(5)
        draft.change("life_source", "on_hit")
        self.assertEqual(draft.answers(5)["life"], {"mode": "conditional", "source": "on_hit", "keep": 0})
        draft.change("life", "none")
        self.assertNotIn("life_source", draft.values)
        self.assertNotIn("life_keep", draft.values)
        draft.change("mana_keep", "-1")
        with self.assertRaisesRegex(q.AnswerError, "1,000,000"):
            draft.answers(5)

    def test_advanced_limits_do_not_overwrite_chaos_resistance(self):
        draft = q.Draft(self.active, FIRST)
        draft.change("elemental", "cap")
        draft.change("chaos", "minimum")
        draft.change("chaos_pct", "-200")
        draft.change("speed_pct", "15.25")
        draft.change("hit_chaos", "5000")
        draft.change("hit_fire", "1000000000")
        snapshot = bp.validate(draft.profile())
        self.assertEqual(snapshot["limits"], {"elemental": "cap", "chaos": -200, "speed_pct": 15.25,
                                               "max_hit": {"chaos": 5000, "fire": 1000000000}})
        self.assertEqual(q.Draft(self.active, snapshot).profile(), snapshot)
        for field, text in (("chaos_pct", "91"), ("hit_chaos", "0"), ("speed_pct", "nan"),
                            ("speed_pct", "-101"), ("speed_pct", "1e9999")):
            draft.change(field, text)
            with self.assertRaises(q.AnswerError) as caught:
                draft.answers(6)
            self.assertEqual(caught.exception.field, field)
            draft = q.Draft(self.active, snapshot)
        draft.change("chaos", "stage")
        self.assertEqual(draft.values["chaos_pct"], "")
        draft.change("hit_chaos", "")
        draft.change("speed_pct", " ")
        self.assertNotIn("chaos", draft.answers(6)["limits"]["max_hit"])
        self.assertIsNone(draft.answers(6)["limits"]["speed_pct"])

    def test_craft_order_is_preserved_only_when_enabled(self):
        draft = self.draft
        draft.change("crafting", True)
        with self.assertRaisesRegex(q.AnswerError, "target"):
            draft.answers(7)
        for target in ("skill_levels", "mana", "defence"):
            draft.toggle("craft", target)
        draft.move("mana", -1)
        draft.move("mana", -1)
        draft.move("skill_levels", 1)
        self.assertEqual(draft.answers(7)["craft"], ["mana", "defence", "skill_levels"])
        draft.change("crafting", False)
        self.assertEqual(draft.answers(7)["craft"], [])

    def test_review_shows_evidence_gaps_and_assumptions(self):
        draft = q.Draft(self.active, PROFILES[-1], review=True)
        text = "\n".join(section for _, section in q.review_sections(draft))
        for label in ("Set 2", "Bonestorm", "Pinnacle", "FullDPS", "missing", "Assumes Leech", "Keep 1200",
                      "3 seconds", "Physical hit", "5,000", "Amulet", "Report only"):
            self.assertIn(label, text)
        with self.assertRaisesRegex(ValueError, bp.UPDATE_SAVE):
            bp.check_selection(draft.profile(), self.active)


class QuickSetupTest(unittest.TestCase):
    def test_two_answers_are_enough(self):
        active = selection()
        active["skills"][0].update(delivery=["spell"], damage=["fire"])
        draft = q.setup(active)
        draft.change("focus", "defence")
        saved = bp.validate(draft.profile())
        bp.check_selection(saved, active)
        self.assertEqual(saved, FIRST | dict(fallback_stage=None, craft=[], focus="defence", protected_skills=[]))
        self.assertEqual(q.setup(active, saved).profile(), saved)

    def test_damage_uses_only_measured_output(self):
        for stats, expected in (({}, "utility"), ({"TotalDPS": 23}, "hit"),
                                ({"FullDPS": 12}, "full"), ({"CombinedDPS": 0}, "player"),
                                ({"MinionCombinedDPS": 9, "CombinedDPS": 0}, "minion")):
            active = selection()
            active["stats"] = stats
            active["skills"][0]["delivery"] = ["minion"]
            draft = q.setup(active)
            self.assertEqual(bp.validate(draft.profile())["metric"], expected)
            self.assertIn(expected, q.form_data(draft)["metrics"])
            self.assertIsNotNone(draft.profile()["life"])


class LiveSetupTest(unittest.TestCase):
    def test_skill_change_during_refresh_waits_for_the_new_gear(self):
        from pathlib import Path
        from unittest.mock import Mock, patch
        from build_controls import BuildControls

        app = Mock(build=Path("fixtures/stormweaver.xml"))
        app.live.ready = False
        app.live.error = None
        app.panel.bounds = None
        active = selection()
        with patch("build_controls.startup", return_value=(None, None, None, "")):
            controls = BuildControls(app)
            self.addCleanup(controls.close)
            controls.job.result(timeout=5)
            controls.tick(0)
        controls.form = q.setup(active)
        controls.form.change("focus", "speed")
        controls.action("skill", "Arctic Armour")
        controls.action("save", None)
        self.assertIsNone(controls.profile)
        self.assertEqual(controls.form.skill, "Ember Fusillade")
        refreshed = selection()
        refreshed["skills"][0]["main"] = False
        refreshed["skills"][1].update(main=True, delivery=["support"])
        refreshed["stats"] = {"EnergyShield": 40}
        app.live.ready = True
        with patch("build_controls.selection_for", return_value=refreshed):
            controls.tick(1)
            if controls.job:
                controls.job.result(timeout=5)
                controls.tick(2)
        profile = bp.validate(controls.form.profile())
        bp.check_selection(profile, refreshed)
        self.assertEqual((profile["skill"], profile["metric"], profile["focus"]),
                         ("Arctic Armour", "utility", "speed"))
