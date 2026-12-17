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
from verify_screen import click_close, panel_bounds, verification_monitor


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
