import tempfile
import unittest
from pathlib import Path

from client_log import ClientLog, LiveState, Zone, discover_log


AREA = '2026/12/17 18:22:25 561063156 2caa05ff [DEBUG Client 35776] Generating level 44 area "G3_town" with seed 1'
LEVEL = "2026/12/17 18:11:20 560398640 3ef23181 [INFO Client 35776] : Example (Stormweaver) is now level 43"


class ClientLogTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "Client.txt"
        self.log = ClientLog("example", self.path)

    def append(self, *lines):
        with self.path.open("ab") as out:
            for line in lines:
                out.write(line.encode() + b"\r\n")

    def test_town_and_hideout_preserve_last_combat_area(self):
        self.append(AREA.replace("44", "41").replace("G3_town", "G3_2"), LEVEL, AREA)
        stage = Zone("G3_2", 41)
        self.assertEqual(self.log.poll(), LiveState(Zone("G3_town", 44), stage, 43))
        self.assertIsNone(self.log.poll())
        self.append(AREA.replace("G3_town", "HideoutLimestone"))
        self.assertEqual(self.log.poll(), LiveState(Zone("HideoutLimestone", 44), stage, 43))

    def test_only_complete_system_records_for_the_named_character_count(self):
        self.append(LEVEL.replace("Example", "Party"), LEVEL.replace("Example", "#Friend: Example"),
                    "chat " + AREA, AREA + " other", LEVEL + " other", LEVEL.replace("INFO", "DEBUG"),
                    LEVEL.replace("Example", "ExampleTwo"), LEVEL.replace("43", "101"),
                    LEVEL.split("Example")[0] + "Player: " + LEVEL)
        self.assertIsNone(self.log.poll())
        with self.path.open("ab") as out:
            out.write(LEVEL.encode())
        self.assertIsNone(self.log.poll())
        self.append("")
        self.assertEqual(self.log.poll(), LiveState(level=43))

    def test_missing_truncated_and_replaced_log(self):
        with self.assertRaises(OSError):
            self.log.poll()
        self.append(AREA, LEVEL)
        self.assertEqual(self.log.poll(), LiveState(Zone("G3_town", 44), level=43))
        self.path.write_text(LEVEL.replace("43", "44") + "\n")
        self.assertEqual(self.log.poll().level, 44)
        self.path.rename(self.root / "Client.old")
        self.append(LEVEL.replace("43", "45"))
        self.assertEqual(self.log.poll().level, 45)

    def test_chat_party_and_replayed_levels_cannot_change_progress(self):
        self.append(LEVEL)
        self.assertEqual(self.log.poll(), LiveState(level=43))
        self.append(LEVEL, LEVEL.replace("level 43", "level 41"),
                    LEVEL.replace("Example", "Friend").replace("43", "51"),
                    LEVEL.replace(": Example", "#Player: : Example").replace("43", "99"),
                    LEVEL.split(" : ")[0] + " @From Friend: " + AREA)
        self.assertIsNone(self.log.poll())
        self.append(LEVEL.replace("level 43", "level 44"))
        self.assertEqual(self.log.poll(), LiveState(level=44))

    def test_discover_nondefault_steam_library(self):
        steam = self.root / "Steam"
        library = self.root / "Games"
        (steam / "steamapps").mkdir(parents=True)
        (steam / "steamapps/libraryfolders.vdf").write_text(
            '"path"\t\t"' + str(library).replace("\\", "\\\\") + '"', encoding="utf-8")
        path = library / "steamapps/common/Path of Exile 2/logs/Client.txt"
        path.parent.mkdir(parents=True)
        path.touch()
        self.assertEqual(discover_log([steam], []), path)
        self.assertEqual(discover_log([], [path.parents[1]]), path)
