import ctypes
import unittest
from unittest.mock import Mock, patch

from hotkey import CopyHook, KeyEvent, Windows


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.windows = Mock()
        self.windows.game.return_value = 42
        self.windows.sequence.return_value = 1
        self.windows.forward.return_value = 7
        self.windows.read.return_value = "item"
        self.hook = CopyHook(self.windows)

    def key(self, vk, up=False, flags=0):
        event = KeyEvent(vk, 0, flags, 0, 0)
        result = self.hook.callback(0, 0x101 if up else 0x100, ctypes.addressof(event))
        self.assertEqual(result, 7)

    def test_one_read_per_press_and_pass_through(self):
        self.key(0xA2)
        for generation in (2, 3):
            self.key(67)
            self.key(67)
            self.key(67, up=True)
            self.windows.sequence.return_value = generation
            self.assertEqual(self.hook.take(float("inf")), "item")
            self.assertIsNone(self.hook.take(float("inf")))
        self.assertEqual(self.windows.read.call_count, 2)
        self.assertEqual(self.windows.forward.call_count, 7)

    def test_ignore_other_keys_modifiers_injected_and_other_apps(self):
        self.key(67)
        self.key(67, up=True)
        self.key(0xA2, flags=16)
        self.key(67)
        self.key(67, up=True)
        self.key(0xA2)
        self.key(67, flags=16)
        self.key(0xA0)
        self.key(67)
        self.key(67, up=True)
        self.key(0xA0, up=True)
        self.key(0x56)
        self.windows.game.return_value = None
        self.key(67)
        self.windows.game.return_value = 42
        self.windows.sequence.return_value = 2
        self.assertIsNone(self.hook.take(float("inf")))
        self.windows.read.assert_not_called()

    def test_stale_focus_change_and_busy_are_never_retried(self):
        self.key(0xA3)
        for generation, game in [(1, 42), (2, 19), (3, 42)]:
            self.windows.game.return_value = 42
            self.key(67)
            self.key(67, up=True)
            self.windows.game.return_value = game
            self.windows.sequence.return_value = generation
            self.windows.read.side_effect = OSError("busy")
            with self.assertRaises(OSError):
                self.hook.take(float("inf"))
            self.assertIsNone(self.hook.take(float("inf")))
        self.windows.read.assert_called_once()


class ClipboardTest(unittest.TestCase):
    @patch("hotkey.user")
    @patch("hotkey.kernel")
    def test_ownerless_clipboard_requires_current_sequence(self, kernel, user):
        user.GetClipboardOwner.return_value = None
        text = ctypes.create_unicode_buffer("item")
        kernel.GlobalSize.return_value = ctypes.sizeof(text)
        kernel.GlobalLock.return_value = ctypes.addressof(text)
        windows = Windows()
        windows.sequence = Mock(return_value=2)
        with self.assertRaises(OSError):
            windows.read(42, 1)
        user.GetClipboardData.assert_not_called()
        self.assertEqual(windows.read(42, 2), "item")
        user.GetClipboardData.assert_called_once_with(13)

    @patch("hotkey.user")
    @patch("hotkey.kernel")
    def test_read_only_once_while_owned_by_game(self, kernel, user):
        user.GetClipboardOwner.return_value = 123
        text = ctypes.create_unicode_buffer("Item Class: Belts\r\nRarity: Rare\0padding")
        kernel.GlobalSize.return_value = ctypes.sizeof(text)
        kernel.GlobalLock.return_value = ctypes.addressof(text)
        windows = Windows()
        windows.sequence = Mock(return_value=2)
        with patch("hotkey.window_pid", return_value=42):
            self.assertEqual(windows.read(42, 2), "Item Class: Belts\r\nRarity: Rare")
            with self.assertRaises(OSError):
                windows.read(19, 2)
            with self.assertRaises(OSError):
                windows.read(42, 1)
        user.GetClipboardData.assert_called_once_with(13)
        self.assertEqual(user.CloseClipboard.call_count, 3)
        kernel.GlobalUnlock.assert_called_once()
