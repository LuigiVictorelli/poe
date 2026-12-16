import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zlib

from compare import verdict


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "fixtures/deadeye.xml"
DEFENCES = ("Life", "EnergyShield", "FireResist", "ColdResist", "LightningResist", "ChaosResist")


def compare(item, build=BUILD, *, pipe=False):
    path = ROOT / "fixtures" / item
    cmd = [sys.executable, "compare.py", str(build), "--json"]
    if not pipe:
        cmd.append(str(path))
    output = subprocess.run(cmd, cwd=ROOT, input=path.read_bytes() if pipe else b"",
                            stdout=subprocess.PIPE, check=True)
    return json.loads(output.stdout)


class TooltipParity(unittest.TestCase):
    def test_bows(self):
        for name, hit, total, percent in [
            ("upgrade", "+23,786.9", "+23,111.7", "+50.3%"),
            ("downgrade", "-22,839.9", "-23,515.1", "-51.2%"),
        ]:
            with self.subTest(name=name):
                data = compare(name + ".txt", pipe=name == "upgrade")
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
        self.assertEqual(swap["verdict"], "downgrade")
        self.assertEqual(swap["reason"], "-10,926 Effective Hit Pool (-28.3%)")
        self.assertIn(swap["reason"], data["tooltip"])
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

    def test_swapping_caps(self):
        before = dict(MissingColdResist=0, MissingFireResist=5, MissingLightningResist=0, CombinedDPS=100)
        after = dict(before, MissingColdResist=30, MissingFireResist=0, CombinedDPS=110)
        decision, reason = verdict(before, after)
        self.assertEqual(decision, "downgrade")
        self.assertIn("Cold", reason)
        self.assertIn("Fire", reason)

    def test_invalid_inputs(self):
        for build, item in [(ROOT / "fixtures/upgrade.txt", b"text"), (BUILD, b""), (BUILD, b"invalid")]:
            with self.subTest(build=build, item=item):
                result = subprocess.run([sys.executable, "compare.py", build, "--json"],
                                        cwd=ROOT, input=item, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
