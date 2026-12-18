import unittest
import xml.etree.ElementTree as ET

import parallel_unittest
from build_profile import check_selection, validate
from compare import ROOT, read_build, read_item
from judge import judge
from suite_runtime import shared_engine
from test_build_profile import FIRST


FIXTURES = ROOT / "fixtures"
STORM = read_build(FIXTURES / "stormweaver.xml")
BELT = read_item(FIXTURES / "belt.txt")
ARMOUR = read_item(FIXTURES / "armour.txt")
RING = read_item(FIXTURES / "ring.txt")
BOOTS = """Item Class: Boots
Rarity: Rare
Shining Step
Rough Greaves
--------
Quality: +20% (augmented)
--------
Item Level: 65
--------
{ Prefix Modifier "Hale" (Tier: 9) - Life }
+12(10-19) to maximum Life
{ Prefix Modifier "Beetle's" (Tier: 8) }
10(6-13)% increased Armour
+10(8-13) to Stun Threshold
{ Suffix Modifier "of the Whelpling" (Tier: 8) }
+7(6-10)% to Fire Resistance
{ Suffix Modifier "of the Seal" (Tier: 8) }
+7(6-10)% to Cold Resistance
{ Suffix Modifier "of the Cloud" (Tier: 8) }
+7(6-10)% to Lightning Resistance"""


def change_spec(class_id, ascendancy_id, internal, nodes):
    tree = ET.fromstring(STORM)
    tree.find("Tree/Spec").attrib.update(
        classId=str(class_id), classInternalId=str(class_id),
        ascendClassId=str(ascendancy_id), ascendancyInternalId=internal, nodes=nodes,
    )
    return ET.tostring(tree, encoding="unicode")


class ComparisonEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = shared_engine()

    def test_selection_reuses_the_saved_build_without_applying_the_swap(self):
        selected = self.engine.run(STORM, "")
        self.assertNotIn("comparisons", selected)
        self.assertEqual((selected["class"], selected["ascendancy"], selected["level"]),
                         ("Sorceress", "Stormweaver", 34))
        self.assertEqual(selected["sets"], [1, 2])
        self.assertEqual(selected["penalty"], -60)
        self.assertNotIn("Ring 3", selected["slots"])
        self.assertIsNone(selected["slots"]["Weapon 2"])
        self.assertEqual(selected["slots"]["Flask 1"], "10")
        main, = [s for s in selected["skills"] if s["main"]]
        self.assertEqual((main["name"], main["effect"], main["group"], main["set"]),
                         ("Ember Fusillade", "EmberFusilladePlayer", 2, 1))
        arctic, = [s for s in selected["skills"] if s["name"] == "Arctic Armour"]
        self.assertEqual(arctic["spirit_reserved"], 30)
        result = self.engine.compare(STORM, BELT)
        self.assertEqual(result["selection"], selected)
        swap, = result["comparisons"]
        self.assertEqual(swap["after_skills"], selected["skills"])
        self.assertEqual(swap["after_slots"], dict(selected["slots"], Belt="candidate"))
        self.assertEqual(swap["before"], selected["stats"])
        self.assertEqual(swap["failures"], [])
        self.assertIn("Freezing Mark requires Dexterity 28 (have 7)", swap["existing_requirements"])
        for stats in (swap["before"], swap["after"]):
            self.assertEqual((stats["Spirit"], stats["SpiritUnreserved"]), (1, -29))
            self.assertEqual((stats["ManaCost"], stats["ManaPerSecondCost"]), (11, 23.375))
            self.assertEqual((stats["LifeCost"], stats["LifePerSecondCost"]), (0, 0))
            self.assertEqual(stats["EffectiveMovementSpeedMod"], 0.97)
            self.assertIs(stats["ChaosImmune"], False)
            self.assertNotIn("FullDPS", stats)
        self.assertEqual(swap["before"]["ManaCostPayablePool"], 490)
        self.assertEqual(swap["before"]["PhysicalMaximumHitTaken"], 860)
        self.assertEqual(swap["before"]["ColdResistTotal"], -32)
        self.assertEqual(swap["after"]["ColdResistOverCap"], 0)
        self.assertEqual(swap["after"]["LifeUnreserved"], 580)
        self.assertEqual(self.engine.run(STORM, ""), selected)

    def test_disabled_gem_penalty_and_unascended_identity(self):
        tree = ET.fromstring(change_spec(7, 0, "", "54447"))
        tree.find(".//Gem[@nameSpec='Arctic Armour']").set("enabled", "false")
        ET.SubElement(tree.find("Config/ConfigSet"), "Input", name="resistancePenalty", number="-20")
        selected = self.engine.run(ET.tostring(tree, encoding="unicode"), "")
        self.assertIsNone(selected["ascendancy"])
        self.assertEqual(selected["penalty"], -20)
        self.assertNotIn("Arctic Armour", {s["name"] for s in selected["skills"]})

    def test_utility_does_not_inherit_the_saved_skill_damage(self):
        selected = self.engine.run(STORM, "", skill="freezing mark")
        main, = [s for s in selected["skills"] if s["main"]]
        self.assertEqual((main["name"], main["delivery"], main["damage"]), ("Freezing Mark", ["support"], []))
        self.assertEqual(selected["stats"]["CombinedDPS"], 0)
        self.assertEqual(selected["stats"]["TotalDPS"], 0)
        self.assertAlmostEqual(self.engine.run(STORM, "")["stats"]["CombinedDPS"], 655.64, places=2)

    def test_alternate_effect_in_a_group_and_ambiguous_gem_alias(self):
        xml = read_build(FIXTURES / "rhoa.pob")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.engine.run(xml, "", skill="Wind Dancer")
        data = self.engine.run(xml, RING, skill="Gale Force")
        self.assertEqual(data["skill"], "Gale Force")
        main, = [s for s in data["selection"]["skills"] if s["main"]]
        self.assertIn("trigger", main["delivery"])
        self.assertNotIn("MinionCombinedDPS", data["selection"]["stats"])
        for swap in data["comparisons"]:
            self.assertAlmostEqual(swap["before"]["CombinedDPS"], 791.57, places=2)
            self.assertEqual([s["name"] for s in swap["after_skills"] if s["main"]], ["Gale Force"])

    def test_alternate_skill_cannot_change_weapon_set(self):
        xml = read_build(FIXTURES / "lich.pob")
        with self.assertRaises(ValueError):
            self.engine.run(xml, "", skill="Unleash")

    def test_weapon_sets_keep_their_slot_ids_separate_from_the_display_label(self):
        for number, suffix in [(2, "Swap"), (3, "Set 3")]:
            with self.subTest(number=number):
                tree = ET.fromstring(STORM)
                for elem in tree.iter():
                    if "weaponSet" in elem.attrib:
                        elem.set("weaponSet", str(number))
                slot = "Weapon 1 " + suffix
                tree.find(".//Slot[@name='Weapon 1']").set("itemId", "0")
                tree.find(f".//Slot[@name='{slot}']").set("itemId", "8")
                data = self.engine.run(ET.tostring(tree, encoding="unicode"), "Rarity: Normal\nVoltaic Staff")
                selected = data["selection"]
                self.assertEqual(selected["weapon_set"], number)
                self.assertIn(number, selected["sets"])
                self.assertNotIn("Weapon 1", selected["slots"])
                self.assertEqual(selected["slots"][slot], "8")
                swap, = data["comparisons"]
                self.assertEqual((swap["slot"], swap["slot_id"]), ("Weapon 1", slot))
                self.assertEqual(swap["after_slots"][slot], "candidate")
                self.assertEqual([s["set"] for s in swap["after_skills"] if s["main"]], [number])
                profile = validate(FIRST | {"weapon_set": number, "locked_slots": [slot], "protected_skills": []})
                check_selection(profile, selected)
                judge(data, profile, {"id": "staff", "stage": "mid", "stage_source": "area"})
                verdict = swap["judgement"]
                print(slot, verdict["grade"], verdict["reason"])
                self.assertEqual((verdict["grade"], verdict["reason_id"]), ("downgrade", "lock_0"))

    def test_level_attributes_and_existing_deficits_are_distinct(self):
        result = self.engine.compare(STORM, ARMOUR)
        self.assertEqual(result["item_info"]["item_level"], 79)
        self.assertEqual(result["item_info"]["required_level"], 63)
        swap, = result["comparisons"]
        self.assertEqual({f["kind"]: f["required"] for f in swap["failures"]},
                         {"level": 63, "attribute": 54})
        self.assertEqual(swap["required_attributes"]["Dex"], 54)
        self.assertEqual([f["message"] for f in swap["failures"]], swap["unmet_requirements"])
        variant = STORM.replace("+12 to Strength", "+21 to Dexterity")
        swap, = self.engine.run(variant, BELT)["comparisons"]
        self.assertEqual({(f["kind"], f["required"]) for f in swap["failures"]},
                         {("attribute", 28), ("attribute", 15)})

    def test_class_and_allocated_passive_restrictions_preserve_legacy_requirements(self):
        item = "Rarity: Rare\nExample\nPlate Belt\nRequires Class Witch\nImplicits: 0\n+30 to maximum Life"
        swap, = self.engine.run(STORM, item)["comparisons"]
        self.assertEqual(swap["unmet_requirements"], [])
        self.assertEqual([f["kind"] for f in swap["failures"]], ["restriction"])
        disabled = STORM.replace("+82 to Accuracy Rating", "Can't use Body Armour")
        swap, = self.engine.run(disabled, ARMOUR)["comparisons"]
        self.assertIsNone(swap["after_slots"]["Body Armour"])
        self.assertIn("restriction", {f["kind"] for f in swap["failures"]})
        for allocated in (True, False):
            nodes = "47175,5852,9988" if allocated else "47175,5852"
            swap, = self.engine.run(change_spec(6, 3, "Warrior3", nodes), ARMOUR)["comparisons"]
            self.assertEqual(any(f["kind"] == "restriction" for f in swap["failures"]), allocated)

    def test_item_grant_removed_even_if_pob_retains_the_saved_group(self):
        variant = STORM.replace('mainSocketGroup="2"', 'mainSocketGroup="1"')
        data = self.engine.run(variant, "Rarity: Normal\nVoltaic Staff")
        swap, = data["comparisons"]
        self.assertEqual([f["kind"] for f in swap["failures"]], ["skill"])
        self.assertIn("Freezing Shards", {s["name"] for s in data["selection"]["skills"]})
        self.assertNotIn("Freezing Shards", {s["name"] for s in swap["after_skills"]})

    def test_ring_occupancy_and_indirect_offhand_loss(self):
        deadeye = read_build(FIXTURES / "deadeye.xml")
        data = self.engine.run(deadeye, RING)
        shots = [s for s in data["selection"]["skills"] if s["name"] == "Ice Shot"]
        self.assertEqual([s["group"] for s in shots], [1, 3, 10])
        self.assertEqual([s["group"] for s in shots if s["main"]], [1])
        for swap in data["comparisons"]:
            expected = data["selection"]["slots"].copy()
            expected[swap["slot_id"]] = "candidate"
            self.assertEqual(swap["after_slots"], expected)
        swap, = self.engine.run(deadeye, "Rarity: Normal\nGelid Staff")["comparisons"]
        self.assertIsNone(swap["after_slots"]["Weapon 2"])
        self.assertNotIn("Ice Shot", {s["name"] for s in swap["after_skills"]})
        self.assertIn("skill", {f["kind"] for f in swap["failures"]})

    def test_unfurled_finger_exposes_an_empty_third_ring(self):
        ritualist = change_spec(8, 3, "Huntress3", "50459,36365,42017,34785")
        data = self.engine.run(ritualist, RING)
        self.assertIsNone(data["selection"]["slots"]["Ring 3"])
        self.assertEqual({s["slot_id"] for s in data["comparisons"]}, {"Ring 1", "Ring 2", "Ring 3"})

    def test_rhoa_aliases_and_minion_metric(self):
        data = self.engine.run(read_build(FIXTURES / "rhoa.pob"), RING)
        gale, = [s for s in data["selection"]["skills"] if s["name"] == "Gale Force"]
        self.assertIn("Wind Dancer", gale["aliases"])
        main, = [s for s in data["selection"]["skills"] if s["main"]]
        self.assertEqual((main["minion"], main["minion_effect"]), ("Rhoa Companion", "MinionMelee"))
        self.assertEqual(main["delivery"], ["companion"])
        self.assertIn("physical", main["damage"])
        for swap in data["comparisons"]:
            self.assertAlmostEqual(swap["after"]["MinionCombinedDPS"], 179.07, places=2)
            self.assertEqual(swap["after_skills"], data["selection"]["skills"])

    def test_closed_advanced_items(self):
        self.check_closed_item("lich.pob", "focus.txt", 3)

    def test_closed_pathfinder_bow(self):
        self.check_closed_item("pathfinder.pob", "upgrade.txt", 4)

    def check_closed_item(self, build, item, suffixes):
        data = self.engine.run(read_build(FIXTURES / build), read_item(FIXTURES / item))
        self.assertEqual(data["item_info"]["affixes"], dict(
            prefix=3, prefix_limit=3, suffix=suffixes, suffix_limit=suffixes, targets={}))

    def test_full_dps_keeps_configured_count(self):
        selected = self.engine.run(read_build(FIXTURES / "pathfinder.pob"), "")
        main, = [s for s in selected["skills"] if s["main"]]
        self.assertEqual((main["name"], main["count"]), ("Gas Arrow", 5))
        self.assertEqual(main["delivery"], ["attack", "ailment"])
        self.assertEqual(main["damage"], ["chaos"])
        self.assertAlmostEqual(selected["stats"]["FullDPS"], 323757.65, places=2)

    def test_advanced_craft_counts_hybrid_once_and_respects_tiers_and_conflicts(self):
        for level, speed in [(64, "25%"), (65, "30%"), (82, "35%")]:
            item = BOOTS.replace("Item Level: 65", f"Item Level: {level}")
            affixes = self.engine.run(STORM, item)["item_info"]["affixes"]
            self.assertEqual((affixes["prefix"], affixes["suffix"]), (2, 3))
            targets = affixes["targets"]
            self.assertEqual(targets["speed"]["side"], "prefix")
            self.assertIn(speed, targets["speed"]["tier"])
            self.assertNotIn("resist", targets)
            self.assertNotIn("life", targets)
            self.assertNotIn("spirit", targets)
        with_speed = BOOTS.replace("Hale", "Runner's").replace(
            "+12(10-19) to maximum Life", "10% increased Movement Speed")
        targets = self.engine.run(STORM, with_speed)["item_info"]["affixes"]["targets"]
        self.assertIn("life", targets)
        self.assertNotIn("speed", targets)

    def test_magic_item_with_one_prefix_has_only_a_suffix_open(self):
        item = BOOTS.split('{ Prefix Modifier "Beetle')[0].replace("Rare\nShining Step\n", "Magic\nHale ")
        info = self.engine.run(STORM, item)["item_info"]
        self.assertEqual(info["base"], "Rough Greaves")
        affixes = info["affixes"]
        self.assertEqual((affixes["prefix_limit"], affixes["suffix_limit"]), (1, 1))
        self.assertEqual(affixes["targets"]["resist"]["side"], "suffix")
        self.assertNotIn("speed", affixes["targets"])

    def test_unverified_copies_do_not_claim_crafting_room(self):
        for raw in [BELT, BOOTS.replace("Hale", "Unknown"), BOOTS.replace("maximum Life", "maximum Mana"),
                    BOOTS.replace("+10(8-13) to Stun Threshold\n", ""),
                    BOOTS + "\n--------\nCorrupted", BOOTS + "\n--------\nMirrored",
                    BOOTS + "\n--------\nUnmodifiable"]:
            self.assertNotIn("affixes", self.engine.run(STORM, raw)["item_info"])

    def test_item_identity_and_immunity_are_independent_of_the_display_name(self):
        belt = self.engine.run(STORM, BELT)["item_info"]
        self.assertEqual((belt["base"], belt["unique"], belt["item_level"]), ("Plate Belt", None, 32))
        unique = self.engine.run(STORM, "Rarity: Unique\nGoldrim\nFelt Cap")["item_info"]
        self.assertEqual((unique["base"], unique["unique"]), ("Felt Cap", "Goldrim"))
        item = "Item Class: Belts\r\nRarity: Rare\r\nPlate Belt\r\n--------\r\nItem Level: 38\r\n--------\r\nUnidentified"
        data = self.engine.run(STORM, item)
        self.assertFalse(data["item_info"]["identified"])
        self.assertEqual(data["comparisons"][0]["failures"][0]["kind"], "unknown")
        item = "Rarity: Rare\nExample\nPlate Belt\nImplicits: 0\nImmune to Chaos Damage"
        swap, = self.engine.run(STORM, item)["comparisons"]
        self.assertIs(swap["before"]["ChaosImmune"], False)
        self.assertIs(swap["after"]["ChaosImmune"], True)


def load_tests(loader, standard_tests, pattern):
    return parallel_unittest.wrap_module(__name__, standard_tests)
