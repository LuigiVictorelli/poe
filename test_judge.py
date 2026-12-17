import json
import unittest
from copy import deepcopy

from judge import judge


def skill(name, group, *, main=False, count=1):
    return dict(name=name, aliases=[], effect=f"effect{group}", group=group, set=1, count=count, main=main)


def stats(**changes):
    values = dict(TotalEHP=1000, CombinedDPS=100, EffectiveMovementSpeedMod=1.15,
                  Spirit=100, SpiritUnreserved=10, LifeCost=0, LifePerSecondCost=0,
                  LifeUnreserved=700, EnergyShield=300, ManaCostPayablePool=180,
                  ManaCost=0, ManaPerSecondCost=0, ManaRegenRecovery=30, ChaosImmune=False)
    for element in ("Fire", "Cold", "Lightning", "Chaos"):
        values[element + "Resist"] = 75
        values["Missing" + element + "Resist"] = 0
        values[element + "MaximumHitTaken"] = 4000
    return values | changes


class JudgementTest(unittest.TestCase):
    def setUp(self):
        skills = [skill("Ember Fusillade", 1, main=True), skill("Arctic Armour", 2)]
        slots = {"Belt": "42", "Weapon 1": "9", "Weapon 2": None, "Ring 1": "11", "Ring 2": "12"}
        self.selection = {"class": "Sorceress", "ascendancy": "Stormweaver", "level": 34, "weapon_set": 1,
                          "sets": [1, 2], "slots": slots, "skills": skills, "penalty": -20}
        self.profile = dict(version=1, character={"class": "Sorceress", "ascendancy": "Stormweaver"},
                            skill="Ember Fusillade", weapon_set=1, metric="player", delivery=["spell"],
                            damage=["fire"], defences=["life", "es"], mana=None, life=None, spare_spirit=0,
                            protected_skills=[], locked_slots=[], focus="balanced", fallback_stage="mid",
                            limits=dict(elemental="stage", chaos="stage", speed_pct=None, max_hit={}), craft=[])
        self.context = dict(id="copy7", stage="mid", stage_source="area", live_level=None,
                            missing_spirit=False, mismatch=False)
        self.item = dict(base="Plate Belt", rarity="RARE", item_level=32, required_level=24, identified=True)
        self.swap = dict(slot_id="Belt", slot="Belt", before=stats(), after=stats(), failures=[],
                         after_skills=deepcopy(skills), after_slots=slots | {"Belt": "candidate"},
                         verdict="upgrade", reason="saved", factors=[], unmet_requirements=[])
        self.result = dict(profile="Stormweaver", warnings=[], tooltip=[], comparisons=[self.swap],
                           item_info=self.item, selection=self.selection)

    def check(self, grade, reason=None):
        self.assertIsNone(judge(self.result, self.profile, self.context))
        record = self.swap["judgement"]
        self.assertEqual(record["grade"], grade, record["reason"])
        if reason:
            self.assertEqual(record["reason_id"], reason)
        self.assertEqual(record["reason_id"], record["facts"][0]["id"])
        self.assertEqual(record["reason"], record["facts"][0]["text"])
        self.assertEqual(len(record["facts"]), len({f["id"] for f in record["facts"]}))
        if grade == "review":
            self.assertEqual(record["confidence"], "unknown")
        json.dumps(record, allow_nan=False)
        return record

    def test_belt_and_sustain_boundary(self):
        self.profile.update(mana=dict(mode="regen", keep=0), protected_skills=["Arctic Armour"],
                            craft=["resist", "life", "regen"])
        self.selection["penalty"] = -60
        before = stats(Spirit=1, SpiritUnreserved=-29, TotalEHP=611.24, ManaCost=11, ManaPerSecondCost=23.375,
                       ManaRegenRecovery=38.4, FireResist=-19, ColdResist=-32, LightningResist=-5,
                       ChaosResist=10, MissingFireResist=94, MissingColdResist=107, MissingLightningResist=80,
                       MissingChaosResist=65)
        after = dict(before, TotalEHP=697.34, ManaRegenRecovery=34.5, FireResist=1, ColdResist=-12,
                     MissingFireResist=74, MissingColdResist=87)
        self.swap.update(before=before, after=after)
        original = deepcopy(self.result)
        record = self.check("upgrade", "ehp")
        self.assertAlmostEqual(record["score"], .04939, places=5)
        self.assertEqual(record["confidence"], "limited")
        self.assertIn("-60%", str(record["warnings"]))
        self.assertIn("Spirit", str(record["warnings"]))
        self.assertEqual(record["craft"]["status"], "Unknown")
        self.swap.pop("judgement")
        self.assertEqual(self.result, original)
        before["ManaRegenRecovery"] = 25.5
        after["ManaRegenRecovery"] = 22.9
        record = self.check("downgrade", "mana_regen")
        self.assertIsNone(record["score"])
        self.assertAlmostEqual(record["facts"][0]["after"], -.475)
        after["ManaRegenRecovery"] = 23.375
        self.check("upgrade", "ehp")

    def test_two_ring_slots_and_three_enabled_ice_shots(self):
        self.profile.update(skill="Ice Shot", delivery=["attack"], damage=["cold"])
        self.profile["limits"]["elemental"] = "cap"
        skills = [skill("Ice Shot", i, main=i == 1) for i in (1, 3, 10)]
        self.selection["skills"] = self.swap["after_skills"] = skills
        self.swap.update(slot_id="Ring 1", after=stats(ColdResist=-10, MissingColdResist=85, CombinedDPS=126))
        other = dict(self.swap, slot_id="Ring 2", after=stats(FireResist=43, MissingFireResist=32, CombinedDPS=138))
        self.result["comparisons"].append(other)
        cold = self.check("downgrade", "cold")
        fire = other["judgement"]
        self.assertEqual((fire["grade"], fire["reason_id"]), ("downgrade", "fire"))
        self.assertEqual(cold["id"], "copy7/1/Ring 1")
        self.assertNotEqual(cold["id"], fire["id"])
        self.assertEqual(cold["facts"][0]["target"], 75)

    def test_gate_priority_and_saved_live_level_in_both_directions(self):
        self.item["required_level"] = 40
        self.swap.update(verdict="unusable", failures=[dict(kind="level", required=40, message="Untranslated")])
        self.check("unusable", "level")
        self.context["live_level"] = 60
        self.check("review", "level")
        self.assertEqual(self.swap["verdict"], "unusable")
        self.swap["after_skills"] = []
        self.check("review", "level")
        self.swap["failures"].append(dict(kind="attribute", required=54, message="Needs Dexterity"))
        self.assertIn("Dexterity", self.check("unusable")["reason"])
        self.context["mismatch"] = True
        self.check("review", "selection")
        self.context.update(mismatch=False, live_level=34)
        self.selection["level"] = 60
        self.swap.update(failures=[], after_skills=self.selection["skills"])
        self.check("review", "level")
        self.context["live_level"] = 50
        self.assertEqual(self.check("unchanged")["confidence"], "limited")

    def test_legality_uses_structured_failures(self):
        self.profile["locked_slots"] = ["Belt"]
        for kind, expected in [("skill", "unusable"), ("restriction", "unusable"), ("unknown", "review")]:
            self.swap["failures"] = [dict(kind=kind, message="Requires level 78")]
            self.check(expected)
        self.swap["failures"] = []
        self.swap["after_skills"][0]["effect"] = "different"
        self.check("unusable", "main")

    def test_protected_identity_count_ambiguity_and_aliases(self):
        self.selection["skills"][1].update(aliases=["Gém"], count=3)
        self.profile["protected_skills"] = ["GE\u0301M"]
        self.swap["after_skills"][1]["count"] = 3
        self.check("unchanged")
        self.swap["after_skills"][1]["count"] = 2
        self.check("downgrade", "skill_1")
        self.swap["after_skills"][1].update(count=3, group=3)
        self.check("downgrade", "skill_1")
        self.selection["skills"].append(skill("Gém", 3))
        self.check("review")

    def test_direct_and_indirect_hand_locks_and_missing_baseline(self):
        self.profile.update(weapon_set=2, locked_slots=["Weapon 1 Swap"])
        self.selection["weapon_set"] = 2
        for s in self.selection["skills"] + self.swap["after_skills"]:
            s["set"] = 2
        self.swap.update(slot_id="Weapon 1 Swap", slot="Weapon 1")
        self.check("review")
        self.selection["slots"]["Weapon 1 Swap"] = "9"
        self.check("downgrade", "lock_0")
        self.swap["slot_id"] = "Weapon 2 Swap"
        self.swap["after_slots"]["Weapon 1 Swap"] = None
        self.check("downgrade", "lock_0")
        self.selection["slots"]["Weapon 1 Swap"] = None
        self.check("unchanged")
        self.swap["after_slots"]["Weapon 1 Swap"] = "9"
        self.check("downgrade", "lock_0")

    def test_missing_and_restored_spirit_and_protected_skill_loss(self):
        self.profile.update(spare_spirit=30, protected_skills=["Arctic Armour"])
        self.swap["before"].update(Spirit=119, SpiritUnreserved=29)
        self.swap["after"].update(Spirit=120, SpiritUnreserved=30)
        del self.swap["before"]["TotalEHP"]
        self.assertIsNone(self.check("upgrade", "spirit")["score"])
        self.swap["after_skills"].pop()
        self.check("downgrade", "skill_1")
        self.swap["after_skills"] = self.selection["skills"]
        self.context["missing_spirit"] = True
        self.check("review", "spirit")
        self.context["missing_spirit"] = False
        self.swap["after"].pop("SpiritUnreserved")
        self.check("review", "spirit")
        self.profile["limits"]["elemental"] = "cap"
        self.swap["after"].update(ColdResist=-10, MissingColdResist=85)
        self.check("downgrade", "cold")

    def test_partial_repair_and_payment_divergence(self):
        self.swap["before"]["SpiritUnreserved"] = -10
        self.swap["after"].update(SpiritUnreserved=-1, TotalEHP=900)
        self.check("downgrade", "ehp")
        self.swap["after"].update(SpiritUnreserved=0, LifeCost=1)
        self.check("review")
        self.swap["after"].pop("LifeCost")
        self.check("review")
        self.swap["after"]["LifeCost"] = 0
        self.check("upgrade", "spirit")
        self.profile["spare_spirit"] = None
        self.check("downgrade", "ehp")

    def test_burst_and_life_leave_one(self):
        self.profile.update(mana=dict(mode="burst", seconds=3, keep=100), life=dict(mode="regen", keep=0))
        for side in ("before", "after"):
            self.swap[side].update(ManaCost=20, ManaPerSecondCost=50, LifeCost=50, LifeUnreserved=51,
                                   LifePerSecondCost=1, LifeRegenRecovery=1)
        self.check("unchanged")
        self.swap["after"]["ManaCostPayablePool"] = 179
        self.check("downgrade", "mana_burst")
        self.swap["after"].pop("ManaRegenRecovery")
        self.check("review", "mana_burst")
        self.swap["after"]["LifeUnreserved"] = 50
        self.check("downgrade", "life_upfront")

    def test_exact_decimal_burst_equality_is_payable(self):
        self.profile["mana"] = dict(mode="burst", seconds=50, keep=100)
        self.swap["after"].update(ManaCost=25, ManaPerSecondCost=1.5, ManaRegenRecovery=.4)
        self.check("unchanged")
        self.swap["after"]["ManaPerSecondCost"] = 1.50000001
        self.check("downgrade", "mana_burst")

    def test_conditional_recovery_does_not_veto(self):
        self.profile["mana"] = dict(mode="conditional", keep=100, source="leech")
        self.swap["after"].update(ManaCost=80, ManaPerSecondCost=150, CombinedDPS=200)
        record = self.check("upgrade", "damage")
        self.assertIn("leech", str(record["warnings"]))
        self.assertEqual(record["confidence"], "limited")
        self.swap["after"]["ManaCost"] = 81
        self.check("downgrade", "mana_upfront")

    def test_each_side_uses_own_cap_and_existing_overcap(self):
        self.profile["limits"].update(elemental="cap", chaos=40)
        self.swap["before"].update(ColdResist=80, ColdResistTotal=90, ColdResistOverCap=10)
        self.swap["after"].update(ColdResistTotal=80, ColdResistOverCap=5)
        record = self.check("unchanged")
        self.assertIn("Cold maximum", str(record["warnings"]))
        facts = {f["id"]: f for f in record["facts"]}
        self.assertEqual(facts["cold"]["before_target"], 80)
        self.assertEqual(facts["cold_overcap"]["after"], 5)
        self.swap["after"].update(ChaosResist=39, MissingChaosResist=36, TotalEHP=2500)
        self.check("downgrade", "chaos")
        self.swap["after"]["ChaosImmune"] = True
        self.check("review", "chaos_immune")
        self.swap["before"]["ChaosImmune"] = True
        self.profile["limits"]["max_hit"] = {"chaos": 5000}
        self.swap["after"].pop("ChaosMaximumHitTaken")
        self.check("upgrade", "ehp")

    def test_multiple_losses_and_net_speed_equality(self):
        self.profile["limits"].update(max_hit={"physical": 4000}, speed_pct=15)
        self.swap["before"]["PhysicalMaximumHitTaken"] = 4000
        self.swap["after"].update(PhysicalMaximumHitTaken=3999, EffectiveMovementSpeedMod=1.149, TotalEHP=1500)
        record = self.check("downgrade", "physical_hit")
        self.assertEqual(record["facts"][1]["id"], "speed")
        self.swap["after"]["PhysicalMaximumHitTaken"] = 4000
        self.check("downgrade", "speed")
        self.swap["after"]["EffectiveMovementSpeedMod"] = 1.15
        self.check("upgrade", "ehp")
        self.swap["after"].pop("EffectiveMovementSpeedMod")
        self.check("review", "speed")
        self.profile["limits"]["speed_pct"] = None
        self.assertAlmostEqual(self.check("upgrade")["score"], 1 / 6)

    def test_all_stage_guides_weights_and_focus(self):
        self.swap["after"].update(CombinedDPS=125, TotalEHP=900, EffectiveMovementSpeedMod=1.25)
        for stage, fire, chaos, score in [
                ("early", 25, 0, .08), ("mid", 50, 0, .06), ("transition", 75, 20, .01),
                ("maps", 75, 30, .04), ("endgame", 75, 50, .07), ("pinnacle", 75, 75, .04)]:
            with self.subTest(stage=stage):
                self.context["stage"] = stage
                record = self.check("upgrade")
                self.assertAlmostEqual(record["score"], score)
                targets = {f["id"]: f["target"] for f in record["facts"]}
                self.assertEqual((targets["fire"], targets["chaos"]), (fire, chaos))
        self.context["stage"] = "mid"
        for focus, score in [("damage", 1.4 / 14), ("defence", .2 / 14), ("speed", .8 / 12)]:
            self.profile["focus"] = focus
            self.assertAlmostEqual(self.check("upgrade")["score"], score)

    def test_transition_survival_reverses_early_upgrade(self):
        self.swap["after"].update(CombinedDPS=110, TotalEHP=900)
        self.context["stage"] = "early"
        early = self.check("upgrade", "damage")
        self.context["stage"] = "transition"
        transition = self.check("downgrade", "ehp")
        self.profile["focus"] = "damage"
        self.context["stage"] = "mid"
        damage = self.check("upgrade", "damage")
        self.profile["focus"] = "defence"
        defence = self.check("downgrade", "ehp")
        for record in early, transition, damage, defence:
            print(record["stage"], record["grade"], record["reason_id"], round(record["score"], 5))

    def test_score_endpoints_ties_and_unrounded_input(self):
        self.swap["before"]["CombinedDPS"] = 79
        self.swap["after"]["CombinedDPS"] = 80
        self.assertEqual(self.check("unchanged")["score"], .005)
        self.swap["before"], self.swap["after"] = self.swap["after"], self.swap["before"]
        self.assertEqual(self.check("unchanged")["score"], -.005)
        self.swap["after"]["CombinedDPS"] = 78.99999
        self.check("downgrade", "damage")
        self.swap["after"].update(CombinedDPS=100, TotalEHP=800)
        record = self.check("unchanged", "ehp")
        self.assertEqual(record["facts"][1]["id"], "damage")
        self.assertEqual(record["confidence"], "high")
        self.context["stage_source"] = "live_level"
        self.assertEqual(self.check("unchanged")["confidence"], "limited")

    def test_soft_guide_clamps_at_cap_and_gaps_offset_pool(self):
        self.context["stage"] = "maps"
        self.swap["before"].update(ColdResist=60)
        self.swap["after"].update(ColdResist=50, MissingColdResist=10, TotalEHP=1250)
        record = self.check("upgrade")
        self.assertAlmostEqual(record["score"], (.20 - .05) / 2)
        self.swap["after"].pop("MissingColdResist")
        self.check("review", "cold")

    def test_only_corresponding_damage_metric_counts(self):
        self.swap["after"]["CombinedDPS"] = 400
        self.profile["metric"] = "minion"
        for side in ("before", "after"):
            self.swap[side].update(MinionTotalDPS=120, MinionCombinedDPS=179.07)
        self.assertEqual(self.check("unchanged")["metric_key"], "MinionCombinedDPS")
        self.swap["after"].pop("MinionCombinedDPS")
        self.check("review", "damage")
        for side in ("before", "after"):
            self.swap[side].update(MinionHitOnly=True, TotalDPS=0, FullDPS=100)
        self.assertEqual(self.check("unchanged")["metric_key"], "MinionTotalDPS")
        self.profile["metric"] = "hit"
        self.swap["after"]["TotalDPS"] = 30
        self.check("upgrade", "damage")
        self.profile["metric"] = "full"
        self.swap["after"]["FullDPS"] = 200
        self.check("upgrade", "damage")
        self.swap["after_skills"][1]["count"] = 2
        self.check("review", "damage")
        self.profile["metric"] = "utility"
        self.swap["after"]["TotalEHP"] = 1250
        record = self.check("upgrade", "ehp")
        self.assertIsNone(record["metric_key"])
        self.assertAlmostEqual(record["score"], .8 / 6)

    def test_one_minion_must_use_the_same_attack(self):
        self.profile["metric"] = "minion"
        self.selection["skills"][0].update(minion="Rhoa", minion_effect="Charge")
        self.swap["after_skills"][0].update(minion="Rhoa", minion_effect="Slam")
        self.swap["before"]["MinionCombinedDPS"] = 100
        self.swap["after"]["MinionCombinedDPS"] = 200
        self.check("review", "damage")
        self.swap["after_skills"][0]["minion_effect"] = "Charge"
        self.check("upgrade", "damage")

    def test_missing_score_evidence_and_safe_proxy(self):
        self.swap["before"]["CombinedDPS"] = float("nan")
        self.check("review", "damage")
        self.swap["before"].update(CombinedDPS=100, TotalEHP=float("inf"))
        self.swap["after"].update(EnergyShield=400, TotalEHP=1500)
        self.check("review", "ehp")
        self.swap["before"]["AdditivePool"] = self.swap["after"]["AdditivePool"] = True
        record = self.check("upgrade", "ehp")
        self.assertEqual(record["confidence"], "limited")
        self.assertIn("proxy", record["reason"])
        self.assertAlmostEqual(record["score"], .4 / 11)
        self.swap["before"]["ChaosImmune"] = self.swap["after"]["ChaosImmune"] = True
        self.check("review", "ehp")

    def test_craft_is_independent_and_requires_verified_room_and_target(self):
        self.assertIsNone(self.check("unchanged")["craft"])
        self.profile["craft"] = ["resist", "speed", "life"]
        self.assertIsNone(self.check("unchanged")["craft"]["rank"])
        targets = dict(resist=dict(side="suffix", tier="T3"), life=dict(side="prefix", tier="T2"),
                       speed=dict(side="prefix", tier="30%"))
        mods = dict(prefix=2, prefix_limit=3, suffix=3, suffix_limit=3, targets=targets)
        self.item.update(affixes=mods, base="Boots", item_level=65)
        self.swap["after"]["SpiritUnreserved"] = -1
        craft = self.check("downgrade", "spirit")["craft"]
        self.assertEqual((craft["status"], craft["side"], craft["target"], craft["tier"]),
                         ("Target possible", "prefix", "speed", "30%"))
        self.assertNotIn("Usable now", craft["text"])
        mods["suffix_limit"] = 4
        preferred = self.check("downgrade")["craft"]
        self.assertGreater(preferred["rank"], craft["rank"])
        mods["targets"] = {}
        self.assertEqual(self.check("downgrade")["craft"]["status"], "Open")
        mods.update(prefix=3, suffix=4)
        self.assertEqual(self.check("downgrade")["craft"]["status"], "Unavailable")
        mods["suffix"] = 5
        self.assertEqual(self.check("downgrade")["craft"]["status"], "Unknown")
        for field in ("mirrored", "corrupted", "unmodifiable"):
            self.item[field] = True
            self.assertEqual(self.check("downgrade")["craft"]["status"], "Unavailable")
            del self.item[field]

    def test_activation_comparisons_and_saved_only_do_not_get_a_grade(self):
        self.check("unchanged")
        for slot in ("Flask 1", "Charm 2"):
            self.swap["slot_id"] = slot
            judge(self.result, self.profile, self.context)
            self.assertNotIn("judgement", self.swap)
        self.swap["slot_id"] = "Belt"
        judge(self.result, None, self.context)
        self.assertNotIn("judgement", self.swap)

    def test_unmodeled_costs_and_unrelated_hard_losses(self):
        for cost in ("ManaPercentCost", "LifePercentPerSecondCost", "WardCost", "ESPerSecondCost", "RageCost"):
            with self.subTest(cost=cost):
                self.swap["after"] = stats(**{cost: 1})
                self.check("review")
                self.swap["after"]["SpiritUnreserved"] = -1
                self.check("downgrade", "spirit")
        self.profile["mana"] = dict(mode="regen", keep=0)
        self.swap["after"] = stats(ManaPercentCost=5, ManaPerSecondCost=31)
        self.check("downgrade", "mana_regen")

    def test_rotation_ignores_nonparticipants_but_checks_unsupported_range(self):
        self.profile.update(metric="full", delivery=["attack", "dot"])
        self.swap["before"]["FullDPS"] = 323757.65
        self.swap["after"]["FullDPS"] = 488119.66
        for skills in (self.selection["skills"], self.swap["after_skills"]):
            skills[0]["full_dps"] = True
            skills[1]["full_dps"] = False
        self.swap["after_skills"].pop()
        self.check("upgrade", "damage")
        self.result["tooltip"] = ["50% reduced Projectile Range (not supported)"]
        record = self.check("review", "range")
        self.assertIn("Projectile Range", str(record["warnings"]))
        self.profile["limits"]["elemental"] = "cap"
        self.swap["after"].update(ColdResist=74, MissingColdResist=1)
        self.check("downgrade", "cold")

    def test_old_requirement_and_changed_basis(self):
        self.swap["existing_requirements"] = ["Old Dexterity deficit"]
        self.assertEqual(self.check("unchanged")["confidence"], "limited")
        self.result["warnings"] = ["PoB2 applied 20% quality on paste (copied 2%)."]
        self.swap["after"].update(TotalEHP=2000, CombinedDPS=110, ColdMaximumHitTaken=5200)
        record = self.check("review", "quality")
        self.assertIn("copied 2%", str(record["warnings"]))
        self.profile["limits"]["max_hit"]["cold"] = 5000
        self.check("review", "cold_hit")
        self.profile["limits"]["max_hit"].clear()
        for warning in ("Copied rune line absent from PoB2's tooltip: mod",
                        "PoB2 did not allocate saved passive nodes 7"):
            self.result["warnings"] = [warning]
            self.check("review", "basis")

    def test_missing_reward_reports_actual_margin_and_needed_total(self):
        self.context["missing_spirit"] = True
        self.profile["spare_spirit"] = 20
        record = self.check("review", "spirit")
        self.assertIn("-10", record["reason"])
        facts = {f["id"]: f for f in record["facts"]}
        self.assertEqual(facts["spirit_required"]["after"], 110)
        self.assertEqual(facts["spirit_total"]["after"], 100)
        self.profile["spare_spirit"] = 0
        self.assertEqual(self.check("unchanged")["confidence"], "limited")

    def test_defence_layers_do_not_inflate_the_score(self):
        self.profile["defences"] = ["life", "es", "mana", "armour", "evasion", "block", "deflection", "ward"]
        layers = dict(ManaUnreserved=100, Armour=400, Evasion=300, EffectiveBlockChance=12,
                      DeflectionRating=15, Ward=111, LifeRegenRecovery=12, EnergyShieldRecharge=70)
        self.swap["before"].update(layers)
        self.swap["after"].update({name: 2 * value for name, value in layers.items()})
        self.swap["after"]["FireMaximumHitTaken"] = 321
        record = self.check("unchanged")
        self.assertEqual(record["score"], 0)
        facts = {f["id"]: f for f in record["facts"]}
        self.assertTrue(facts.keys() >= set(self.profile["defences"]))
        self.assertEqual(facts["weakest_hit"]["after"], 321)

    def test_craft_exclusions_and_magic_limits(self):
        self.profile["craft"] = ["life"]
        self.item["affixes"] = dict(prefix=0, suffix=1, prefix_limit=1, suffix_limit=1,
                                    targets=dict(life=dict(side="prefix", tier="T3")))
        for rarity in ("normal", "unique"):
            self.item["rarity"] = rarity
            self.assertEqual(self.check("unchanged")["craft"]["status"], "Unavailable")
        self.item.update(rarity="magic", identified=False)
        self.assertEqual(self.check("unchanged")["craft"]["status"], "Unknown")
        self.item["identified"] = True
        craft = self.check("unchanged")["craft"]
        self.assertEqual(craft["status"], "Target possible")
        self.assertIn("Usable now", craft["text"])
        self.item["affixes"]["prefix"] = 1
        self.assertEqual(self.check("unchanged")["craft"]["status"], "Unavailable")


if __name__ == "__main__":
    unittest.main()
