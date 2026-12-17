import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

from chat import compare_item
from compare import read_build
from live_build import import_character


def character():
    return {
        "name": "Example", "level": 43, "class": "Sorceress1", "league": "Standard",
        "passives": {"hashes": [4739, 44484]},
        "equipment": [{
            "inventoryId": "Belt", "name": "Synthetic Cord", "typeLine": "Plate Belt",
            "id": "example-belt", "ilvl": 35, "frameType": 2,
            "implicitMods": ["+150 to Armour", "Has 1 Charm Slot"],
            "explicitMods": ["+24 to maximum Life"],
        }],
        "skills": [{"typeLine": "Ember Fusillade", "properties": [{"name": "Level", "values": [["7", 0]]}]}],
    }


class LiveBuildTest(unittest.TestCase):
    def setUp(self):
        self.build = Path(self.enterContext(tempfile.TemporaryDirectory())) / "live/character.xml"

    def test_stock_import_and_comparison(self):
        import_character(character(), self.build)
        xml = ET.fromstring(read_build(self.build))
        self.assertEqual(xml.find("Build").get("level"), "43")
        self.assertIn("4739", xml.find("Tree/Spec").get("nodes").split(","))
        result = compare_item(self.build, Path("fixtures/belt.txt").read_text())
        self.assertEqual(result["ascendancy"], "Stormweaver")
        self.assertEqual(result["skill"], "Ember Fusillade")
        swap, = result["comparisons"]
        self.assertEqual(swap["replaced"], "Synthetic Cord, Plate Belt")
        self.assertEqual(swap["after"]["Life"] - swap["before"]["Life"], 36)

    def test_incomplete_import_preserves_last_good_snapshot(self):
        self.build.parent.mkdir()
        self.build.write_bytes(b"old")
        data = character()
        del data["passives"]
        with self.assertRaises(ValueError):
            import_character(data, self.build)
        self.assertEqual(self.build.read_bytes(), b"old")
        self.assertEqual(list(self.build.parent.iterdir()), [self.build])
