import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

import parallel_unittest
from compare import _check_lua, rank, read_build, read_item, verdict
from suite_runtime import fresh_engine, shared_engine as engine, shared_worker
from workers import CompareWorker


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "fixtures/deadeye.xml"
STORMWEAVER = ROOT / "fixtures/stormweaver.xml"
DEFENCES = ("Life", "EnergyShield", "FireResist", "ColdResist", "LightningResist", "ChaosResist")


def compare(item, build=BUILD, *, pipe=False):
    path = ROOT / "fixtures" / item
    if not pipe:
        result = engine().compare(read_build(Path(build)), read_item(path))
        return json.loads(json.dumps(result))
    cmd = [sys.executable, "compare.py", str(build), "--json"]
    output = subprocess.run(cmd, cwd=ROOT, input=path.read_bytes(),
                            stdout=subprocess.PIPE, check=True)
    return json.loads(output.stdout)


class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.worker = shared_worker()

    def cli(self, *args, input=None):
        command = [sys.executable, ROOT / "compare.py", *args]
        return self.worker.run(command, timeout=60, input=input, cwd=ROOT)

    def test_piped_item_and_file_use_the_warmed_worker(self):
        self.worker.warm()
        child = self.worker.process
        belt = ROOT / "fixtures/belt.txt"
        result = self.cli(STORMWEAVER, "--json", input=belt.read_bytes())
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        data = json.loads(result.stdout)
        self.assertEqual(data["skill"], "Ember Fusillade")
        swap, = data["comparisons"]
        self.assertEqual((swap["verdict"], swap["reason"]), ("upgrade", "+86 Effective Hit Pool (+14.1%)"))
        text = self.cli(STORMWEAVER, "--tooltip", belt)
        self.assertEqual((text.returncode, text.stderr), (0, b""))
        self.assertIn(b"UPGRADE  |  +86 Effective Hit Pool (+14.1%)", text.stdout)
        self.assertIn(b"PoB2 tooltip", text.stdout)
        self.assertIs(self.worker.process, child)

    def test_switches_groups_and_effects_then_restores_the_saved_selection(self):
        tree = ET.fromstring(read_build(ROOT / "fixtures/rhoa.pob"))
        tree.find("Build").set("mainSocketGroup", "3")
        folder = self.enterContext(tempfile.TemporaryDirectory())
        build = Path(folder) / "wind dancer.xml"
        ET.ElementTree(tree).write(build, encoding="utf-8")

        def selection(*args):
            result = self.cli(build, "--selection", *args)
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            return json.loads(result.stdout)

        saved = selection()
        main, = [s for s in saved["skills"] if s["main"]]
        self.assertEqual((main["name"], main["group"]), ("Wind Dancer", 3))
        gale = selection("--skill", "Gale Force")
        self.assertAlmostEqual(gale["stats"]["CombinedDPS"], 791.57, places=2)
        self.assertEqual(selection("--skill=Gale Force"), gale)
        arrow = selection("--skill", "Lightning Arrow")
        self.assertEqual([s["name"] for s in arrow["skills"] if s["main"]], ["Lightning Arrow"])
        self.assertEqual(selection("--skill", "Gale Force"), gale)
        self.assertEqual(selection(), saved)

    def test_rejected_requests_do_not_consume_the_next_line(self):
        for args, item, message in [
            (["--selection", "--fingerprint", "changed"], None, b"Save changed"),
            (["--json"], None, b"No item supplied"),
            (["--json"], b"invalid", b"PoB"),
            (["--unknown"], None, b"unrecognized arguments"),
        ]:
            with self.subTest(args=args, item=item):
                result = self.cli(STORMWEAVER, *args, input=item)
                self.assertEqual((result.returncode, result.stdout), (2, b""))
                self.assertIn(b"compare.py: error: ", result.stderr)
                self.assertIn(message, result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)
        result = self.cli(STORMWEAVER, "--selection")
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout)["level"], 34)

    def test_timeout_during_write_and_unexpected_exit_are_recoverable(self):
        command = [sys.executable, "-B", ROOT / "compare.py", STORMWEAVER, "--selection"]
        with CompareWorker() as worker:
            worker.warm()
            first = worker.process
            with self.assertRaises(subprocess.TimeoutExpired):
                worker.run(command, timeout=.05, input=b"x" * 1_000_000)
            self.assertIsNotNone(first.poll())
            worker.warm()
            worker.process.kill()
            worker.process.wait(timeout=5)
            result = worker.run(command, timeout=60)
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertEqual(json.loads(result.stdout)["ascendancy"], "Stormweaver")
            last = worker.process
        self.assertEqual(last.returncode, 0)
        with self.assertRaises(OSError):
            worker.run(command, timeout=1)


class TooltipParity(unittest.TestCase):
    def test_unique_item_lookup(self):
        xml = read_build(STORMWEAVER)
        for title, expected in [("Goldrim", "Goldrim"), ("Unknown Helmet", None)]:
            with self.subTest(title=title):
                item = engine().run(xml, f"Rarity: Unique\n{title}\nFelt Cap")["item_info"]
                self.assertEqual(item["unique"], expected)
                self.assertEqual(item["required_level"], 10)

    def test_character_rune_mods_load_lazily(self):
        eng = engine()
        eng.run(read_build(STORMWEAVER), "")
        lua, state = eng._lua, eng._state
        script = (
            b'local slot = build.itemsTab.runeSlots["Helmet Rune #1"]\n'
            b'local found\n'
            b'for _, rune in ipairs(slot.list) do\n'
            b'    if rune.name == "Desert Rune" then found = rune; break end\n'
            b'end\n'
            b'assert(found and #found.mods > 0 and found.mods[1].source == "Rune:Desert Rune")\n'
        )
        _check_lua(lua, state, lua.luaL_loadstring(state, script))
        _check_lua(lua, state, lua.lua_pcall(state, 0, 0, 0))

    def test_corrupt_first_build_recovers(self):
        belt = read_item(ROOT / "fixtures/belt.txt")
        fresh = fresh_engine()
        with self.assertRaises(RuntimeError):
            fresh.run("<PathOfBuilding2><Build", belt)
        lua, state = fresh._lua, fresh._state
        _check_lua(lua, state, lua.luaL_loadstring(state, b'assert(collectgarbage("isrunning"))'))
        _check_lua(lua, state, lua.lua_pcall(state, 0, 0, 0))
        data = fresh.compare(read_build(STORMWEAVER), belt)
        self.assertEqual(data["skill"], "Ember Fusillade")
        swap, = data["comparisons"]
        self.assertEqual((swap["verdict"], swap["after"]["Life"]), ("upgrade", 580))

    def test_stormweaver_belt(self):
        data = compare("belt.txt", STORMWEAVER)
        self.assertEqual(data["ascendancy"], "Stormweaver")
        self.assertEqual(data["profile"], "Stormweaver")
        swap, = data["comparisons"]
        self.assertEqual(swap["unmet_requirements"], [])
        self.assertEqual(swap["verdict"], "upgrade")
        self.assertEqual(swap["reason"], "+86 Effective Hit Pool (+14.1%)")
        self.assertTrue(any("Cold" in factor and "Fire" in factor for factor in swap["factors"]))

        with tempfile.TemporaryDirectory() as folder:
            build = Path(folder) / "less-regen.xml"
            xml = STORMWEAVER.read_text(encoding="utf-8")
            build.write_text(xml.replace("66% increased Mana Regeneration Rate\n", "", 1), encoding="utf-8")
            swap, = compare("belt.txt", build)["comparisons"]
        before, after = swap["before"], swap["after"]
        self.assertEqual(before["ManaRegenRecovery"], 25.5)
        self.assertEqual(after["ManaRegenRecovery"], 22.9)
        for stats in (before, after):
            self.assertEqual(stats["ManaPerSecondCost"], 23.375)
        self.assertEqual(swap["verdict"], "downgrade")
        self.assertIn("Stormweaver", swap["reason"])
        self.assertIn("mana", swap["reason"])
        self.assertIn("+86 Effective Hit Pool (+14.1%)", swap["factors"])
        self.assertEqual(verdict(before, after)[0], "upgrade")
        self.assertEqual(verdict(after, before, "Stormweaver")[0], "upgrade")

    def test_bows(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            runs = {
                "upgrade": pool.submit(compare, "upgrade.txt", pipe=True),
                "downgrade": pool.submit(compare, "downgrade.txt"),
            }
        for name, hit, total, percent in [
            ("upgrade", "+23,786.9", "+23,111.7", "+50.3%"),
            ("downgrade", "-22,839.9", "-23,515.1", "-51.2%"),
        ]:
            with self.subTest(name=name):
                data = runs[name].result()
                self.assertEqual(data["ascendancy"], "Deadeye")
                self.assertEqual(data["profile"], "generic")
                self.assertEqual(data["skill"], "Ice Shot")
                swap, = data["comparisons"]
                self.assertEqual(swap["slot"], "Weapon 1")
                self.assertEqual(swap["replaced"], "Grim Nock, Warmonger Bow")
                self.assertEqual(swap["verdict"], name)
                self.assertIn(percent, swap["reason"])
                before, after = swap["before"], swap["after"]
                self.assertAlmostEqual(before["CombinedDPS"], 45942.067882659, places=5)
                for stats in (before, after):
                    self.assertEqual([stats[k] for k in DEFENCES], [1680, 2349, 75, 75, 76, 74])
                self.assertEqual(f"{after['TotalDPS'] - before['TotalDPS']:+,.1f}", hit)
                delta = f"{after['CombinedDPS'] - before['CombinedDPS']:+,.1f}"
                self.assertEqual(delta, total)
                line = f"{total} Total DPS inc. Ignite ({percent})"
                self.assertIn(line, data["tooltip"])
                print(f"{name:10} CLI {delta}    PoB2 {line}", flush=True)

    def test_ring_slots_with_build_code(self):
        with tempfile.TemporaryDirectory() as folder:
            code = Path(folder) / "export.txt"
            code.write_bytes(base64.urlsafe_b64encode(zlib.compress(BUILD.read_bytes())))
            data = compare("ring.txt", code)
        slots = {swap["slot"]: swap for swap in data["comparisons"]}
        self.assertEqual(set(slots), {"Ring 1", "Ring 2"})
        for slot, resists in [("Ring 1", [75, -10, 1, 74]), ("Ring 2", [43, 55, 55, 59])]:
            swap = slots[slot]
            self.assertEqual([swap["after"][k] for k in DEFENCES[2:]], resists)
            self.assertGreater(swap["after"]["CombinedDPS"], swap["before"]["CombinedDPS"])
            self.assertEqual(swap["verdict"], "downgrade")
        self.assertIn("-85% Cold Resistance", data["tooltip"])
        self.assertIn("-15% Chaos Resistance", data["tooltip"])

    def test_body_armour(self):
        data = compare("armour.txt")
        swap, = data["comparisons"]
        self.assertEqual(swap["after"]["Life"], 1460)
        self.assertEqual(swap["after"]["EnergyShield"], 2836)
        self.assertIn("-220 Total Life (-13.1%)", data["tooltip"])
        self.assertIn("+487 Energy Shield (+20.7%)", data["tooltip"])
        self.assertEqual(swap["verdict"], "unusable")
        self.assertIn("Grim Nock, Warmonger Bow", swap["reason"])
        self.assertIn("Dexterity 163 (have 138)", swap["reason"])
        for skill in ("Ice Shot", "Snipe", "Projected Mirage", "Tornado Shot", "Barrage"):
            self.assertIn(f"{skill} requires Dexterity 157 (have 138)", swap["unmet_requirements"])
        self.assertNotIn("Mana Remnants", swap["reason"])
        loss = "-10,926 Effective Hit Pool (-28.3%)"
        self.assertIn(loss, swap["factors"])
        self.assertIn(loss, data["tooltip"])
        self.assertTrue(any("+12% to Lightning Resistance" in w for w in data["warnings"]))

    def test_current_tree_focus(self):
        data = compare("focus.txt", ROOT / "fixtures/lich.pob")
        swap, = data["comparisons"]
        self.assertIsNone(swap["replaced"])
        self.assertEqual(swap["after"]["EnergyShield"] - swap["before"]["EnergyShield"], 912)
        self.assertIn("+958.1 Hit DPS (+14.7%)", data["tooltip"])
        self.assertIn("+27% Cold Resistance", data["tooltip"])
        self.assertTrue(any("20% quality" in w for w in data["warnings"]))

    def test_full_dps(self):
        data = compare("upgrade.txt", ROOT / "fixtures/pathfinder.pob")
        swap, = data["comparisons"]
        self.assertEqual(swap["dps_key"], "FullDPS")
        self.assertEqual(swap["reason"], "+164,362.0 Full DPS (+50.8%)")
        self.assertIn(swap["reason"], data["tooltip"])

    def test_minion(self):
        data = compare("ring.txt", ROOT / "fixtures/rhoa.pob")
        self.assertEqual(data["skill"], "Rhoa Mount")
        for swap in data["comparisons"]:
            self.assertEqual(swap["dps_key"], "MinionCombinedDPS")
            self.assertAlmostEqual(swap["before"]["MinionCombinedDPS"], 179.1, places=1)

    def test_invalid_inputs(self):
        cases = [(ROOT / "fixtures/upgrade.txt", b"text"), (BUILD, b""), (BUILD, b"invalid")]
        with ThreadPoolExecutor(max_workers=3) as pool:
            runs = [
                pool.submit(subprocess.run, [sys.executable, "compare.py", build, "--json"],
                            cwd=ROOT, input=item, capture_output=True)
                for build, item in cases
            ]
        for (build, item), run in zip(cases, runs):
            with self.subTest(build=build, item=item):
                result = run.result()
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                self.assertNotIn(b"Traceback", result.stderr)


class Requirements(unittest.TestCase):
    def compare_text(self, item, build=STORMWEAVER, change=None):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / "item.txt"
            candidate.write_text(item, encoding="utf-8")
            if change:
                xml = build.read_text(encoding="utf-8")
                build = Path(folder) / "variant.xml"
                build.write_text(xml.replace(*change, 1), encoding="utf-8")
            return compare(candidate, build)["comparisons"]

    def test_all_candidate_blockers_override_gain(self):
        data = compare("armour.txt", STORMWEAVER)
        swap, = data["comparisons"]
        self.assertEqual(swap["verdict"], "unusable")
        self.assertEqual(len(swap["unmet_requirements"]), 2)
        self.assertIn("level 63 (have 34)", swap["reason"])
        self.assertIn("Dexterity 54 (have 7)", swap["reason"])
        self.assertIn("Requires level 63. Build is level 34.", data["warnings"])
        self.assertIn("+151 Effective Hit Pool (+24.8%)", swap["factors"])

    def test_level_only(self):
        for swap in compare("ring.txt", STORMWEAVER)["comparisons"]:
            self.assertEqual(swap["verdict"], "unusable")
            self.assertEqual(swap["unmet_requirements"], [swap["reason"]])
            self.assertIn("level 60 (have 34)", swap["reason"])

    def test_cannot_use_strength_from_either_item_in_replaced_slot(self):
        swap, = self.compare_text(
            "Rarity: Rare\nStronghold\nSteel Plate\nImplicits: 0\n+12 to Strength",
            change=("+15 to maximum Energy Shield", "+12 to Strength"),
        )
        self.assertEqual(swap["verdict"], "unusable")
        self.assertEqual(swap["unmet_requirements"], [swap["reason"]])
        self.assertIn("Strength 45 (have 42)", swap["reason"])

    def test_only_one_ring_breaks_a_gem(self):
        swaps = self.compare_text(
            "Rarity: Rare\nFrost Loop\nIron Ring\nImplicits: 0\n+10 to Dexterity",
            change=("+13 to Strength", "+21 to Dexterity"),
        )
        slots = {s["slot"]: s for s in swaps}
        self.assertEqual(slots["Ring 1"]["verdict"], "unusable")
        self.assertEqual(slots["Ring 1"]["unmet_requirements"], ["Freezing Mark requires Dexterity 28 (have 17)"])
        self.assertEqual(slots["Ring 2"]["unmet_requirements"], [])

    def test_worsened_skill_and_support_shortfalls(self):
        swaps = self.compare_text("Rarity: Normal\nIron Ring", change=("+13 to Strength", "+5 to Dexterity"))
        swap = next(s for s in swaps if s["slot"] == "Ring 1")
        self.assertEqual(swap["verdict"], "unusable")
        self.assertIn("Freezing Mark requires Dexterity 28 (have 7)", swap["reason"])
        self.assertIn("Support Gems", swap["reason"])
        self.assertIn("Dexterity 15 (have 7)", swap["reason"])

    def test_incompatible_weapon(self):
        swap, = self.compare_text("Rarity: Normal\nGelid Staff", BUILD)
        self.assertEqual(swap["verdict"], "unusable")
        self.assertIn("Ice Shot", swap["reason"])
        self.assertIn("Bow", swap["reason"])
        self.assertIn("Staff", swap["reason"])

    def test_selected_skill_granted_by_outgoing_staff(self):
        swap, = self.compare_text(
            "Rarity: Normal\nVoltaic Staff", change=('mainSocketGroup="2"', 'mainSocketGroup="1"'),
        )
        self.assertEqual(swap["verdict"], "unusable")
        self.assertIn("Freezing Shards", swap["reason"])
        self.assertIn("Brood Roar", swap["reason"])

    def test_requirements_override_mana_coverage(self):
        before = dict(ManaRegenRecovery=9, ManaPerSecondCost=10)
        after = dict(before, ManaRegenRecovery=10)
        decision, factor = verdict(before, after, "Stormweaver")
        self.assertEqual(decision, "upgrade")
        result = rank(before, after, "Stormweaver", ["Requires level 60 (have 34)"])
        self.assertEqual(result["verdict"], "unusable")
        self.assertIn(factor, result["factors"])


class BuildTradeoffs(unittest.TestCase):
    def test_relative_damage_and_survival(self):
        for damage, expected in [(100, "upgrade"), (1000, "downgrade")]:
            before = dict(CombinedDPS=damage, TotalEHP=1000)
            after = dict(CombinedDPS=damage + 20, TotalEHP=900)
            self.assertEqual(verdict(before, after)[0], expected)

    def test_main_reason_and_balanced_trade(self):
        before = dict(CombinedDPS=100, TotalEHP=120)
        after = dict(CombinedDPS=101, TotalEHP=180)
        self.assertEqual(verdict(before, after), ("upgrade", "+60 Effective Hit Pool (+50.0%)"))
        self.assertEqual(verdict(before, dict(CombinedDPS=120, TotalEHP=100))[0], "unchanged")

    def test_largest_resistance_gap_matters_more(self):
        for cold, fire, expected in [(50, 10, "upgrade"), (10, 50, "downgrade")]:
            before = dict(MissingColdResist=cold, MissingFireResist=fire, MissingLightningResist=0)
            after = dict(before, MissingColdResist=cold - 5, MissingFireResist=fire + 5)
            self.assertEqual(verdict(before, after)[0], expected)

    def test_chaos_shortfall(self):
        before = dict(MissingChaosResist=50, MissingColdResist=5)
        after = dict(MissingChaosResist=40, MissingColdResist=15)
        self.assertEqual(verdict(before, after)[0], "upgrade")

    def test_defences_count_once(self):
        before = dict(CombinedDPS=100, TotalEHP=100, Life=100, EnergyShield=0, MissingColdResist=0)
        after = dict(before, CombinedDPS=115, TotalEHP=90, Life=90, MissingColdResist=10)
        self.assertEqual(verdict(before, after)[0], "upgrade")

    def test_missing_totals(self):
        self.assertEqual(verdict({}, {})[0], "unchanged")
        before = dict(Life=100, EnergyShield=10, CombinedDPS=None, TotalDPS=100)
        after = dict(before, TotalEHP=float("inf"), EnergyShield=30, TotalDPS=95)
        self.assertEqual(verdict(before, after), ("upgrade", "Life + ES increased"))
        self.assertEqual(verdict(before, dict(after, EnergyShield=10))[0], "downgrade")

    def test_mana_cost_and_missing_data(self):
        before = dict(ManaRegenRecovery=10, ManaPerSecondCost=10)
        after = dict(before, ManaPerSecondCost=11)
        self.assertEqual(verdict(before, after, "Stormweaver")[0], "downgrade")
        self.assertEqual(verdict(before, after)[0], "unchanged")
        for partial in [{}, {"ManaPerSecondCost": 11}, {"ManaRegenRecovery": 10},
                        dict(before, ManaPerSecondCost=0)]:
            self.assertEqual(verdict(partial, after, "Stormweaver")[0], "unchanged")
            self.assertEqual(verdict(before, partial, "Stormweaver")[0], "unchanged")

    def test_swapping_caps(self):
        before = dict(MissingColdResist=0, MissingFireResist=5, MissingLightningResist=0, CombinedDPS=100)
        capped = dict(before, MissingFireResist=0)
        self.assertEqual(verdict(before, capped), ("upgrade", "Reached the resistance cap for Fire"))
        self.assertEqual(verdict(capped, before), ("downgrade", "Below the resistance cap for Fire"))
        after = dict(before, MissingColdResist=30, MissingFireResist=0, CombinedDPS=110)
        decision, reason = verdict(before, after)
        self.assertEqual(decision, "downgrade")
        self.assertIn("Cold", reason)
        self.assertIn("Fire", reason)


def load_tests(loader, standard_tests, pattern):
    return parallel_unittest.wrap_module(__name__, standard_tests)


if __name__ == "__main__":
    unittest.main()
