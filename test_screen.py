import unittest
from unittest.mock import patch

from verify_screen import Monitor, choose_monitor, panel_bounds


class MonitorTest(unittest.TestCase):
    def test_prefers_non_primary_by_flag_in_either_order(self):
        primary = Monitor(0, 0, 2560, 1440)
        other = Monitor(-1920, -250, 0, 830)
        displays = [(primary, True), (other, False)]
        self.assertEqual(choose_monitor(displays), other)
        self.assertEqual(choose_monitor(displays[::-1]), other)
        self.assertEqual(other.client(100, 90, 800, 480), (-1820, -160, 800, 480))
        self.assertEqual(panel_bounds(other.client(100, 90, 800, 480)), (-1794, -138, -1472, 298))

    def test_only_display_keeps_original_replay_bounds(self):
        screen = Monitor(0, 0, 3840, 2160)
        self.assertEqual(choose_monitor([(screen, True)], ci=True), screen)
        with self.assertRaises(RuntimeError):
            choose_monitor([(screen, True)])
        self.assertEqual(panel_bounds(screen.client(20, 40, 2560, 1440)), (46, 116, 582, 842))
        self.assertEqual(panel_bounds(screen.client(0, 0, 960, 820)), (26, 47, 562, 773))

    def test_small_display_fits_client_and_scales_panel(self):
        screen = Monitor(1920, -600, 2720, 0)
        client = screen.client(20, 40, 2560, 1440)
        self.assertEqual(client, (1920, -600, 800, 600))
        self.assertEqual(panel_bounds(client), (1946, -573, 2348, -28))
        self.assertEqual(screen.client(100, 90, 800, 480), (1920, -510, 800, 480))
        self.assertEqual(screen.client(-30, -50, 320, 240), (1920, -600, 320, 240))

    @patch("builtins.print")
    def test_window_must_be_inside_monitor_and_match_layout(self, _):
        screen = Monitor(-800, 0, 0, 600)
        with patch("verify_screen.window_rect", return_value=(-500, 0, 1, 400)):
            with self.assertRaises(RuntimeError):
                screen.check("Spill", 1)
        with patch("verify_screen.window_rect", return_value=(-500, 0, 0, 400)):
            screen.check("On edge", 1)
            with self.assertRaises(RuntimeError):
                screen.check("Wrong size", 1, (-500, 0, 0, 399))

    def test_no_silent_primary_fallback_on_bad_enumeration(self):
        with self.assertRaises(RuntimeError):
            choose_monitor([])
        with self.assertRaises(RuntimeError):
            choose_monitor([(Monitor(0, 0, 800, 600), True), (Monitor(800, 0, 1600, 600), True)], ci=True)
