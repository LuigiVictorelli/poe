import ctypes as c
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from hotkey import CopyHook
from install import install
import overlay
import tray
from verify_overlay import Recording, drag, drive, wait
from verify_screen import panel_bounds, verification_monitor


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
    @patch("sys.__stderr__", None)
    @patch("sys.argv", ["overlay.py", "missing.xml"])
    def test_missing_save_without_console_shows_a_dialog(self, user):
        with self.assertRaises(SystemExit):
            overlay.main()
        user.MessageBoxW.assert_called_once()
        self.assertIn("missing.xml", user.MessageBoxW.call_args.args[1])

    def test_tray_quit_exits_mainloop_cleanly(self):
        subprocess.run([sys.executable, "-B", "-c", "import test_desktop; test_desktop.quit_from_tray()"],
                       check=True, timeout=50)

    def test_drag_follows_game_and_survives_restart(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(folder) / "position.txt"
        path.write_text("broken", encoding="utf-8")
        for restart in (False, True):
            subprocess.run([sys.executable, "-B", "-c", "import test_desktop; test_desktop.positions()",
                            str(path), str(int(restart))], check=True, timeout=50)


def positions():
    path = Path(sys.argv[1])
    restart = bool(int(sys.argv[2]))
    with verification_monitor() as monitor:
        windows = Recording(monitor.client(0, 0, 800, 480))
        hook = CopyHook(windows)
        app = overlay.Overlay(Path("fixtures/stormweaver.xml"), hook, position_path=path)
        initial = panel_bounds(windows.area)
        left, top, right, bottom = initial
        dx, dy = min(100, monitor.right - right), min(16, monitor.bottom - bottom)
        moved = left + dx, top + dy, right + dx, bottom + dy

        def check(label, expected):
            time.sleep(.25)
            assert bool(overlay.user.IsWindowVisible(app.panel.hwnd)) == bool(expected)
            monitor.check(label, hook.panel, expected)

        def journey():
            hook.toggle = True
            if not restart:
                check("Default after bad save", initial)
                drag(app, 0, 0)
                drag(app, dx, dy, y=530)
                check("Outside title", initial)
                assert path.read_text() == "broken"
                drag(app, dx, dy, held=lambda: check("Held through sync", moved))
                check("After drag", moved)
                app.window.evaluate_js("document.getElementById('hide').click()")
                check("Red X", None)
                hook.toggle = True
                check("Reopened", moved)
                overlay.user.PostMessageW(app.panel.hwnd, overlay.WM_CLOSE, 0, 0)
                check("Window close", None)
                hook.toggle = True
                check("F9", moved)
                windows.area = monitor.client(monitor.right - monitor.left, monitor.bottom - monitor.top, 320, 400)
                check("Game at edge", (monitor.right - 268, monitor.bottom - 363, monitor.right, monitor.bottom))
            windows.area = monitor.client(0, 0, 640, 400)
            x, y, r, b = panel_bounds(windows.area)
            resized = moved[0], moved[1], moved[0] + r - x, moved[1] + b - y
            check("Restarted" if restart else "Resized", resized)
            if restart:
                drag(app, -moved[0] + monitor.left - 5, -moved[1] + monitor.top - 5)
                check("Top left", (monitor.left, monitor.top, monitor.left + r - x, monitor.top + b - y))
                windows.area = monitor.client(60, 50, 640, 400)
                new_x, new_y = windows.area[:2]
                check("Follow from edge", (new_x, new_y, new_x + r - x, new_y + b - y))
                drag(app, monitor.right - new_x - 110, monitor.bottom - new_y - 30)
                check("Bottom right", (monitor.right - (r - x), monitor.bottom - (b - y),
                                       monitor.right, monitor.bottom))

        drive(app, monitor, journey)


@patch("tray.notify", return_value=True)
def quit_from_tray(notify):
    with verification_monitor() as monitor:
        hook = CopyHook(Recording(monitor.client(0, 0, 800, 480)))
        hook.instance_name += "-test-" + str(os.getpid())
        app = overlay.Overlay(Path("fixtures/stormweaver.xml"), hook)

        def journey():
            nonlocal future, window
            icon = c.cast(notify.call_args.args[1], c.POINTER(tray.Icon)).contents
            assert "stormweaver" in icon.tip
            window = c.c_void_p(icon.window)
            tray.user.SendMessageW(window, tray.TASKBAR_CREATED, 0, 0)
            future = app.engine.submit(app.workers.run, [sys.executable, "-c", "import time; time.sleep(20)"],
                                       timeout=25)
            wait(future.running, "worker")
            time.sleep(.25)
            with patch("tray.quit_selected", side_effect=[False, True]):
                tray.user.SendMessageW(window, tray.WM_TRAY, 1, tray.WM_RBUTTONUP)
                assert not app.quitting and not future.done()
                tray.user.SendMessageW(window, tray.WM_TRAY, 1, tray.WM_RBUTTONUP)
                assert app.quitting

        future = window = None
        drive(app, monitor, journey, listen=True)
        assert future.result(timeout=5).returncode != 0
        assert not tray.user.IsWindow(window)
        assert [call.args[0] for call in notify.call_args_list] == [tray.NIM_ADD, tray.NIM_ADD, tray.NIM_DELETE]
