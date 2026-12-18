import ctypes
from contextlib import ExitStack
import os
import unittest
from unittest.mock import Mock, patch

from hotkey import CopyHook, F9, KeyEvent, Windows
from overlay import HCBT_ACTIVATE, Panel


class CopyTest(unittest.TestCase):
    def setUp(self):
        self.windows = Mock()
        self.windows.game.return_value = 42
        self.windows.sequence.return_value = 1
        self.windows.forward.return_value = 7
        self.windows.read.return_value = "item"
        self.hook = CopyHook(self.windows)

    @patch.object(CopyHook, "instance_name", f"Local\\GearCheckTest-{os.getpid()}")
    @patch("hotkey.user")
    def test_only_one_copy_listener_per_session(self, user):
        with self.hook:
            with self.assertRaisesRegex(OSError, "already running"):
                with CopyHook(self.windows):
                    self.fail("A second listener started")
            user.SetWindowsHookExW.assert_called_once()
        with CopyHook(self.windows):
            self.assertEqual(user.SetWindowsHookExW.call_count, 2)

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

    def test_plain_f9_once_per_press_only_over_game_or_panel(self):
        self.hook.panel = 99
        self.windows.in_scope.return_value = False
        self.key(F9)
        self.windows.in_scope.return_value = True
        self.key(F9)
        self.key(F9, up=True)
        for modifier in (0xA2, 0xA0, 0xA4, 0x5B):
            self.key(modifier)
            self.key(F9)
            self.key(F9, up=True)
            self.key(modifier, up=True)
        self.key(F9, flags=16)
        self.key(F9, flags=2)
        self.windows.in_scope.assert_called_once_with(99)
        self.assertFalse(self.hook.toggle)
        self.key(F9)
        self.key(F9, up=True, flags=16)
        self.key(F9)
        self.assertTrue(self.hook.toggle)
        self.key(F9, up=True)
        self.key(F9)
        self.assertFalse(self.hook.toggle)
        self.windows.sequence.assert_not_called()
        self.windows.read.assert_not_called()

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


class PanelTest(unittest.TestCase):
    @patch("overlay.user")
    def test_activation_guard_only_allows_explicit_input_and_other_windows(self, user):
        root = Mock()
        root.Handle.ToInt64.return_value = 123
        panel = Panel(root, CopyHook(Mock()))
        panel.bounds = (0, 0, 536, 726)
        user.CallNextHookEx.return_value = 0
        with ExitStack() as listeners:
            panel.guard_activation(listeners)
            guard = user.SetWindowsHookExW.call_args.args[1]
            self.assertEqual(guard(HCBT_ACTIVATE, 123, 0), 1)
            self.assertEqual(guard(HCBT_ACTIVATE, 456, 0), 0)
            user.SetForegroundWindow.side_effect = lambda hwnd: guard(HCBT_ACTIVATE, hwnd.value, 0)
            panel.focus_input()
            self.assertEqual(user.CallNextHookEx.call_args.args[1:], (HCBT_ACTIVATE, 123, 0))
            self.assertEqual(guard(HCBT_ACTIVATE, 123, 0), 1)
        user.UnhookWindowsHookEx.assert_called_once_with(user.SetWindowsHookExW.return_value)

    @patch("overlay.work_area", Mock(return_value=(-800, -600, 0, -40)))
    @patch("overlay.user")
    def test_first_show_fits_work_area_even_if_game_extends_off_screen(self, user):
        root = Mock()
        root.Handle.ToInt64.return_value = 0x123
        hook = CopyHook(Mock())
        hook.windows.client.return_value = -980, -750, 1280, 900
        panel = Panel(root, hook)
        panel.sync(True)
        self.assertEqual(user.SetWindowPos.call_args.args[2:6], (-800, -600, 402, 545))

    @patch("hotkey.user")
    @patch("hotkey.is_game", side_effect=lambda hwnd: hwnd == 42)
    def test_panel_keeps_game_bounds_but_cannot_arm_copy(self, is_game, user):
        windows = Windows()
        user.IsIconic.return_value = False

        def client_rect(hwnd, pointer):
            rect = ctypes.cast(pointer, ctypes.POINTER(ctypes.wintypes.RECT)).contents
            rect.right, rect.bottom = 800, 600
            return True

        user.GetClientRect.side_effect = client_rect
        user.GetForegroundWindow.return_value = 42
        self.assertEqual(windows.client(99), (0, 0, 800, 600))
        user.GetForegroundWindow.return_value = 99
        self.assertTrue(windows.in_scope(99))
        self.assertEqual(windows.client(99), (0, 0, 800, 600))
        self.assertIsNone(windows.game())
        user.IsIconic.return_value = True
        self.assertIsNone(windows.client(99))
        user.IsIconic.return_value = False
        user.GetForegroundWindow.return_value = 123
        self.assertFalse(windows.in_scope(99))
        self.assertIsNone(windows.client(99))

    @patch("overlay.work_area", Mock(return_value=(-1920, 0, 1920, 1080)))
    @patch("overlay.user")
    def test_copy_reveals_follows_and_only_entry_activates(self, user):
        root = Mock()
        root.Handle.ToInt64.return_value = 0x123
        hook = CopyHook(Mock())
        panel = Panel(root, hook)
        hook.windows.client.return_value = -1000, 20, 900, 700
        panel.sync(False)
        user.SetWindowPos.assert_not_called()
        panel.sync(True)
        panel.sync(False)
        user.SetWindowPos.assert_called_once()
        self.assertEqual(user.SetWindowPos.call_args.args[2:], (-974, 67, 447, 605, 0x50))
        hook.windows.client.return_value = 0, 0, 320, 480
        panel.sync(False)
        self.assertEqual(user.SetWindowPos.call_args.args[2:], (26, 58, 268, 363, 0x50))
        user.SetForegroundWindow.assert_not_called()
        panel.focus_input()
        root.webview.Focus.assert_called_once()
        hook.windows.client.return_value = None
        panel.sync(False)
        root.Hide.assert_called_once_with()
        hook.windows.client.return_value = 0, 0, 320, 480
        panel.sync(False)
        self.assertEqual(user.SetWindowPos.call_count, 3)
        hook.toggle = True
        panel.sync(False)
        panel.sync(False)
        self.assertIsNone(panel.bounds)
        user.SetForegroundWindow.assert_called_once_with(panel.hwnd)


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
