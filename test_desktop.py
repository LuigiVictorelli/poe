import ctypes as c
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from hotkey import CopyHook, F9, KeyEvent
from install import install
import overlay
import tray
from verify_screen import click_close, drag, panel_bounds, verification_monitor


@patch("tray.notify", return_value=True)
def quit_from_tray(notify):
    c.windll.kernel32.SetErrorMode(2)
    with verification_monitor() as monitor:
        root = tk.Tk()
        hook = Mock(toggle=False)
        hook.take.return_value = None
        panel = overlay.Overlay(root, Path("fixtures/stormweaver.xml"), hook)
        monitor.place("Tray Quit panel", hook.panel)
        with tray.tray(overlay.ASSETS / "icon.ico", "Stormweaver", panel.quit):
            icon = c.cast(notify.call_args.args[1], c.POINTER(tray.Icon)).contents
            window = c.c_void_p(icon.window)
            with patch("tray.quit_selected", return_value=True):
                click = threading.Thread(target=tray.user.SendMessageW,
                                         args=(window, tray.WM_TRAY, 1, tray.WM_RBUTTONUP))
                root.after_idle(click.start)
                root.mainloop()
                click.join()


class DesktopTest(unittest.TestCase):
    def test_reinstall_with_spaces_and_accents(self):
        with tempfile.TemporaryDirectory(prefix="Gear Check á ") as temp:
            build = Path(temp) / "my build.xml"
            build.write_bytes(Path("fixtures/stormweaver.xml").read_bytes())
            install(Path("fixtures/deadeye.xml"), temp)
            link = install(build, temp)
            self.assertEqual(link, Path(temp).resolve() / "Gear Check.lnk")
            self.assertTrue(link.is_file())
            with self.assertRaises(ValueError):
                install(Path("fixtures/belt.txt"), temp)
            script = """
                [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
                $link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:GEAR_LINK)
                @($link.TargetPath, $link.Arguments, $link.WorkingDirectory, $link.IconLocation) | ConvertTo-Json
            """
            result = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script],
                                             env={**os.environ, "GEAR_LINK": str(link)})
            target, args, cwd, icon = json.loads(result)
            self.assertEqual(Path(target), Path(sys.executable).with_name("pythonw.exe"))
            self.assertEqual(args, f'"{Path("overlay.py").resolve()}" "{build.resolve()}"')
            self.assertEqual(Path(cwd), Path.cwd())
            self.assertEqual(Path(icon.removesuffix(",0")), overlay.ASSETS / "icon.ico")

    @patch("overlay.user")
    @patch("sys.stderr", None)
    @patch("sys.argv", ["overlay.py", "missing.xml"])
    def test_missing_save_without_console_shows_a_dialog(self, user):
        with self.assertRaises(SystemExit):
            overlay.main()
        user.MessageBoxW.assert_called_once()
        self.assertIn("missing.xml", user.MessageBoxW.call_args.args[1])

    def test_tray_quit_exits_mainloop_cleanly(self):
        subprocess.run([sys.executable, "-B", "-c", "import test_desktop; test_desktop.quit_from_tray()"],
                       check=True, timeout=10)

    def test_close_hides_until_f9(self):
        monitor = self.enterContext(verification_monitor())
        root = tk.Tk()
        windows = Mock()
        windows.client.return_value = monitor.client(0, 0, 1920, 1080)
        windows.forward.return_value = 0
        hook = CopyHook(windows)
        app = overlay.Overlay(root, Path("fixtures/stormweaver.xml"), hook)
        hwnd = app.panel.hwnd

        def check(visible):
            root.after(100, root.quit)
            root.mainloop()
            self.assertTrue(overlay.user.IsWindow(hwnd))
            self.assertEqual(bool(overlay.user.IsWindowVisible(hwnd)), visible)
            monitor.check("F9 panel", hook.panel, panel_bounds(windows.client.return_value) if visible else None)

        def show():
            for message in (0x100, 0x101):
                key = KeyEvent(F9)
                hook.callback(0, message, c.addressof(key))
            check(True)

        try:
            monitor.place("Hidden panel", hook.panel)
            show()
            click_close(app)
            check(False)
            windows.client.return_value = monitor.client(100, 90, 800, 480)
            show()
            click_close(app)
            check(False)
            show()
            overlay.user.PostMessageW(hwnd, overlay.WM_CLOSE, 0, 0)
            check(False)
            show()
        finally:
            if overlay.user.IsWindow(hwnd):
                root.destroy()

    def test_drag_follows_game_and_survives_restart(self):
        monitor = self.enterContext(verification_monitor())
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "position.txt"
        path.write_text("broken", encoding="utf-8")
        windows = Mock()
        windows.client.return_value = monitor.client(0, 0, 800, 480)

        def start():
            hook = CopyHook(windows)
            app = overlay.Overlay(tk.Tk(), Path("fixtures/stormweaver.xml"), hook, position_path=path)
            monitor.place("Hidden panel", hook.panel)
            hook.toggle = True
            return app

        def check(label, expected):
            app.root.after(150, app.root.quit)
            app.root.mainloop()
            self.assertEqual(bool(overlay.user.IsWindowVisible(app.panel.hwnd)), expected is not None)
            monitor.check(label, app.hook.panel, expected)

        initial = panel_bounds(windows.client.return_value)
        left, top, right, bottom = initial
        dx, dy = min(100, monitor.right - right), min(16, monitor.bottom - bottom)
        moved = left + dx, top + dy, right + dx, bottom + dy
        app = start()
        try:
            check("Default after bad save", initial)
            drag(app, 0, 0)
            drag(app, dx, dy, y=530)
            check("Outside title", initial)
            self.assertEqual(path.read_text(encoding="utf-8"), "broken")
            drag(app, dx, dy, held=lambda: check("Held through sync", moved))
            check("After drag", moved)
            drag(app, -30, 10, x=484, y=90)
            check("Red X with motion", None)
            app.hook.toggle = True
            check("Reopened", moved)
            windows.client.return_value = monitor.client(monitor.right - monitor.left,
                                                         monitor.bottom - monitor.top, 320, 400)
            check("Game at edge", (monitor.right - 268, monitor.bottom - 363, monitor.right, monitor.bottom))
            windows.client.return_value = monitor.client(0, 0, 640, 400)
            x, y, r, b = panel_bounds(windows.client.return_value)
            resized = moved[0], moved[1], moved[0] + r - x, moved[1] + b - y
            check("Resized", resized)
        finally:
            app.root.destroy()
        app = start()
        try:
            check("Restarted", resized)
            drag(app, -app.px(268) - dx, -app.px(64) - dy)
            check("Top left", (monitor.left, monitor.top, monitor.left + r - x, monitor.top + b - y))
            windows.client.return_value = monitor.client(60, 50, 640, 400)
            new_x, new_y = windows.client.return_value[:2]
            check("Follow from edge", (new_x, new_y, new_x + r - x, new_y + b - y))
            drag(app, monitor.right - new_x - app.px(268) - 1,
                 monitor.bottom - new_y - app.px(64) - 1)
            check("Bottom right", (monitor.right - (r - x), monitor.bottom - (b - y),
                                   monitor.right, monitor.bottom))
        finally:
            app.root.destroy()

    @patch("tray.notify", return_value=True)
    def test_cancel_then_quit_during_comparison(self, notify):
        monitor = self.enterContext(verification_monitor())
        root = tk.Tk()
        hook = Mock(toggle=False)
        hook.take.return_value = None
        panel = overlay.Overlay(root, Path("fixtures/stormweaver.xml"), hook)
        monitor.place("Comparison panel", hook.panel)
        started = threading.Event()
        original = subprocess.Popen

        def launch(*args, **kwargs):
            child = original(*args, **kwargs)
            started.set()
            return child

        with tray.tray(overlay.ASSETS / "icon.ico", "Stormweaver", panel.quit):
            icon = c.cast(notify.call_args.args[1], c.POINTER(tray.Icon)).contents
            self.assertIn("Stormweaver", icon.tip)
            window = c.c_void_p(icon.window)
            tray.user.SendMessageW(window, tray.TASKBAR_CREATED, 0, 0)
            with patch("subprocess.Popen", launch):
                future = panel.engine.submit(panel.workers.run,
                                             [sys.executable, "-c", "import time; time.sleep(15)"], timeout=20)
                self.assertTrue(started.wait(5))
            with patch("tray.quit_selected", side_effect=[False, True]):
                tray.user.SendMessageW(window, tray.WM_TRAY, 1, tray.WM_RBUTTONUP)
                root.update()
                self.assertTrue(root.winfo_exists())
                self.assertFalse(future.done())
                tray.user.SendMessageW(window, tray.WM_TRAY, 1, tray.WM_RBUTTONUP)
                root.update()
            self.assertNotEqual(future.result(timeout=5).returncode, 0)
            with self.assertRaises(OSError):
                panel.workers.run([sys.executable, "-V"], timeout=1)
        self.assertFalse(tray.user.IsWindow(window))
        self.assertEqual([call.args[0] for call in notify.call_args_list],
                         [tray.NIM_ADD, tray.NIM_ADD, tray.NIM_DELETE])
