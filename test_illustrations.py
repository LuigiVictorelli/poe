from concurrent.futures import Future
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from build_session import Settings
from illustrations import Illustrations


class LocalPermissions(unittest.TestCase):
    def test_no_implicit_network_access_and_local_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "local_settings.json"
            self.assertEqual(Settings.load(path), Settings())
            settings = Settings(wiki=True, path="Client.txt", character="Example")
            settings.save(path)
            self.assertEqual(Settings.load(path), settings)
            path.write_text('{"wiki":"enabled"}')
            self.assertFalse(Settings.load(path).wiki)


class TurnArtwork(unittest.TestCase):
    def setUp(self):
        self.art = Illustrations()
        self.art.cache = Mock()
        self.requests = {}

        def request(title, variant):
            self.requests[title, variant] = Future()
            return self.requests[title, variant]

        self.art.cache.request.side_effect = request

    def turn(self, base, unique=None, identified=True):
        result = {"item": "Random rare name", "item_info": {"base": base, "unique": unique, "identified": identified},
                  "selection": {"skills": [{"main": False, "name": "Disabled"}]}}
        return {"comparison": result, "icons": self.art.start(result)}

    def test_only_identified_unique_then_verified_base(self):
        turn = self.turn("Felt Cap", "Goldrim")
        self.assertEqual(list(self.requests), [("Goldrim", "unique")])
        self.requests["Goldrim", "unique"].set_result(None)
        self.art.poll(turn)
        self.assertEqual(turn["icons"]["item"].variant, "base")
        self.assertEqual(turn["icons"]["item"].title, "Felt Cap")
        self.turn("Plate Belt", "Unverified", identified=False)
        self.assertEqual(list(self.requests)[-1], ("Plate Belt", "base"))

    @patch("illustrations.tk.PhotoImage")
    def test_late_image_stays_on_its_original_turn(self, photo):
        earlier = self.turn("Plate Belt")
        latest = self.turn("Breach Ring")
        self.requests["Plate Belt", "base"].set_result(Mock(png=b"image", url="page"))
        self.assertFalse(self.art.poll(latest))
        photo.assert_not_called()
        self.assertTrue(self.art.poll(earlier))
        self.assertIsNone(latest["icons"]["item"].image)
        self.assertIs(earlier["icons"]["item"].image, photo.return_value)
