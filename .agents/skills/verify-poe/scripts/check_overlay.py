#!/usr/bin/env python
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import ctypes as c
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
from unittest.mock import patch

ROOT = Path.cwd()
BUILD = Path("fixtures/stormweaver.xml")
sys.path.insert(0, str(ROOT))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextmanager
def game_window(monitor, area):
    import win32api
    import win32con
    import win32gui as gui
    import win32process
    from hotkey import is_game

    def receive(hwnd, message, key, data):
        if message in (win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP):
            return gui.GetFocus() == hwnd
        return gui.DefWindowProc(hwnd, message, key, data)

    previous = gui.GetForegroundWindow()
    require(not is_game(previous), "Cannot activate a test window over live PoE2")
    game = gui.WNDCLASS()
    game.lpszClassName = "POEWindowClass"
    game.hInstance = win32api.GetModuleHandle(None)
    game.hbrBackground = gui.GetStockObject(win32con.BLACK_BRUSH)
    game.lpfnWndProc = receive
    atom = gui.RegisterClass(game)
    hwnd = gui.CreateWindow(atom, "Path of Exile 2", win32con.WS_POPUP,
                            *area, 0, 0, game.hInstance, None)

    def activate(target):
        current = win32api.GetCurrentThreadId()
        other = win32process.GetWindowThreadProcessId(previous)[0]
        win32process.AttachThreadInput(current, other, True)
        try:
            if target == hwnd:
                gui.ShowWindow(hwnd, win32con.SW_SHOW)
            gui.SetForegroundWindow(target)
        finally:
            win32process.AttachThreadInput(current, other, False)

    try:
        x, y, width, height = area
        monitor.check("Generated game", hwnd, (x, y, x + width, y + height))
        try:
            activate(hwnd)
        except win32api.error as error:
            if error.winerror != 5 or error.funcname != "AttachThreadInput":
                raise
            print("verified-unreachable: generated game activation and question focus:", error)
            yield None
        else:
            print("Generated game HWND", hwnd, "previous foreground", previous)
            with patch("hotkey.is_game", lambda handle: handle == hwnd and is_game(handle)):
                yield hwnd
    finally:
        try:
            if gui.GetForegroundWindow() == hwnd and gui.IsWindow(previous):
                # Explorer can leave a taskbar child in the foreground after tray Quit.
                activate(gui.GetAncestor(previous, win32con.GA_ROOT))
        finally:
            gui.DestroyWindow(hwnd)
            gui.UnregisterClass(atom, game.hInstance)


@contextmanager
def active_game(monitor, area):
    from concurrent.futures import Future, ThreadPoolExecutor
    from threading import Event
    import win32gui as gui
    from verify_screen import physical_pixels

    ready = Future()
    stop = Event()

    def pump():
        try:
            with physical_pixels(), game_window(monitor, area) as game:
                ready.set_result(game)
                while not stop.wait(.01):
                    gui.PumpWaitingMessages()
        except Exception as exc:
            if not ready.done():
                ready.set_exception(exc)
            raise

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(pump)
        try:
            yield ready.result(timeout=10)
        finally:
            stop.set()
            task.result()


def check_clicks(game, area):
    import win32con
    import win32gui as gui

    for x, y in [(8, 8), (area[2] - 8, 8)]:
        point = area[0] + x, area[1] + y
        require(gui.WindowFromPoint(point) == game, f"Click intercepted at {point}")
        for msg, key in [(win32con.WM_LBUTTONDOWN, 1), (win32con.WM_LBUTTONUP, 0)]:
            require(gui.SendMessage(game, msg, key, x | y << 16), "Game lost keyboard focus")


def replay(proof, monitor, mode=None):
    import win32gui as gui
    from hotkey import CopyHook, F9, KeyEvent, Windows, window_pid
    from overlay import Overlay
    from verify_overlay import Recording, check_table, screenshot, wait_for
    from verify_overlay import drive, drag, mouse, send_input, wait, wait_panel
    from verify_screen import panel_bounds

    class Game(Recording, Windows):
        game = Windows.game
        in_scope = Windows.in_scope
        allowed = None

        def client(self, panel):
            if not self.allowed or gui.GetForegroundWindow() not in (self.allowed, panel):
                return None
            return Windows.client(self, panel)

    area = monitor.client(0, 0, 960, 820)
    bounds = panel_bounds(area)
    left, top, right, bottom = bounds
    dx, dy = min(120, area[0] + area[2] - right), min(24, (area[1] + area[3] - bottom) // 2)
    offset = left + dx - area[0], top + dy - area[1]
    resized = monitor.client(88, 54, 800, 700)

    def placed(client):
        x, y, r, b = panel_bounds(client)
        width, height = r - x, b - y
        left = min(client[0] + offset[0], monitor.right - width)
        top = min(client[1] + offset[1], monitor.bottom - height)
        return left, top, left + width, top + height

    position = proof / "position.txt"
    screen = monitor
    if mode == "--popup":
        import win32api
        from verify_screen import Monitor
        display = win32api.GetMonitorInfo(win32api.MonitorFromPoint(monitor[:2]))
        screen = Monitor(*display["Monitor"])
        area = screen.left, screen.top, screen.right - screen.left, screen.bottom - screen.top
        offset = 620, 222
        position = proof / "fullscreen.txt"
        position.write_text("%d %d" % offset, encoding="ascii")
        bounds = placed(area)
    elif mode == "--restart":
        area = resized
        bounds = placed(area)
    recording = Game(area)
    hook = CopyHook(recording)

    def press(*keys):
        for vk in (*keys, keys[-1]):
            event = KeyEvent(vk)
            hook.callback(0, 0x100, c.addressof(event))
        for vk in reversed(keys):
            event = KeyEvent(vk, 0, 128)
            hook.callback(0, 0x101, c.addressof(event))

    def check(action, visible):
        wait_panel(panel, bounds if visible else None, action)
        foreground = gui.GetForegroundWindow()
        print(action, "panel", panel, "visible", gui.IsWindowVisible(panel), "foreground", foreground)
        require(gui.IsWindow(panel) and bool(gui.IsWindowVisible(panel)) == visible, action)
        monitor.check(action, panel, bounds if visible else None)
        require(foreground == expected, f"Foreground changed during {action}")

    app = Overlay(BUILD, hook, position_path=position)
    panel = expected = None

    def fullscreen(game):
        changes = []
        app.window.native.VisibleChanged += lambda sender, event: changes.append(sender.Visible)
        print(sys.executable, "popup", hex(gui.GetWindowLong(game, -16) & 0xffffffff),
              "exstyle", hex(gui.GetWindowLong(game, -20)), "offset", offset)
        for cycle in range(3):
            for visible in (True, False):
                press(F9)
                check("F9 show" if visible else "F9 hide", visible)
                if visible and not cycle:
                    screenshot(app, proof / "fullscreen.png")
                check_clicks(game, area)
                check("Game clicks", visible)
                require(changes == [visible], f"Unexpected visibility changes {changes}")
                changes.clear()
        print("PASS fullscreen F9 and game clicks")

    def journey():
        nonlocal panel, expected, bounds, recording
        panel = hook.panel
        with active_game(screen, area) as game:
            if game:
                recording.allowed = game
                require(recording.game() == window_pid(game), "Generated game is not foreground")
                require(recording.client(panel) == area, f"Expected game client {area}")
                expected = game
            else:
                expected = gui.GetForegroundWindow()
                require(expected and expected != panel, "No external foreground window")
                print("Recorded game bounds", area, "external foreground", expected)
                hook.windows = recording = Recording(area)
            check("Startup", False)
            if mode == "--popup":
                if game:
                    fullscreen(game)
                return bool(game)
            press(F9)
            if mode == "--restart":
                check("Restart", True)
                screenshot(app, proof / "restart.png")
                print("PASS restored offset in new process", offset)
                return bool(game)
            check("F9 show", True)
            screenshot(app, proof / "ready.png")
            press(F9)
            check("F9 hide", False)
            press(162, ord("C"))
            recording.sequence_number += 1
            print(wait_for(app, ["Havoc Strap", "BETTER", "Onslaught Tether",
                                 "Effective Hit Pool\t611\t697\t+86", "Life\t544\t580\t+36",
                                 "Mana Regen/s\t38.4\t34.5\t-3.9"]))
            check("Recorded Ctrl+C", True)
            require(recording.reads == 1, f"Clipboard reads: {recording.reads}")
            screenshot(app, proof / "verdict.png")
            check_table(app)
            bounds = placed(area)
            drag(app, dx, dy, held=lambda: check("Drag held through sync", True))
            check("After release", True)
            screenshot(app, proof / "drag.png")
            if game:
                gui.MoveWindow(game, *resized, True)
                x, y, width, height = resized
                monitor.check("Moved and resized game", game, (x, y, x + width, y + height))
            else:
                recording.area = resized
            bounds = placed(resized)
            check("Move and resize", True)
            screenshot(app, proof / "resized.png")
            app.window.evaluate_js("document.getElementById('hide').click()")
            check("Red X", False)
            press(F9)
            check("F9 after red X", True)
            check_table(app)
            screenshot(app, proof / "reopened.png")
            if not game:
                print("PASS recorded bounds, external foreground preserved")
                return False
            x, y = app.window.evaluate_js("const r = document.getElementById('question').getBoundingClientRect(); [r.x+15,r.y+10]")
            from System import Action
            import win32process
            # DevTools clicks don't grant foreground rights. Share input only between our two test windows.
            owner = win32process.GetWindowThreadProcessId(panel)[0]
            target = win32process.GetWindowThreadProcessId(game)[0]
            win32process.AttachThreadInput(owner, target, True)
            try:
                mouse(app, "mousePressed", x, y)
                mouse(app, "mouseReleased", x, y)
                wait(lambda: gui.GetForegroundWindow() == panel, "Question field focus", 3)
                print("Question click foreground", gui.GetForegroundWindow())
                monitor.check("Question click", panel, bounds)
                require(app.window.evaluate_js("document.activeElement.id === 'question'"), "Wrong input")
                send_input(app, "insertText", text="Which belt?")
                require(app.window.evaluate_js("document.querySelector('#question').value === 'Which belt?'"),
                        "Question field did not accept text")
                app.window.native.Invoke(Action(lambda: gui.SetForegroundWindow(game)))
            finally:
                win32process.AttachThreadInput(owner, target, False)
            print("PASS generated game retained focus until question click")
            return True

    return drive(app, monitor, journey)


def drive(proof, log):
    if sys.platform != "win32":
        print("verified-unreachable: panel and shortcut require a Windows desktop")
        return 2

    import win32gui as gui
    from hotkey import is_game
    from verify_screen import verification_monitor

    foreground = gui.GetForegroundWindow()
    if not foreground or is_game(foreground):
        print("verified-unreachable: no foreground window or live PoE2 in foreground")
        return 2

    doctor = [sys.executable, "-B", "verify.py", "--doctor", BUILD]
    subprocess.run(doctor, stdout=log, stderr=log, check=True)
    if "--fullscreen" in sys.argv:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        return subprocess.run([pythonw, "-uB", __file__, "--popup", proof], stdout=log, stderr=log).returncode
    with verification_monitor() as monitor:
        generated = replay(proof, monitor)
        restart = subprocess.run([sys.executable, "-B", __file__, "--restart", proof],
                                 stdout=log, stderr=log)
        if restart.returncode == 2:
            generated = False
        else:
            restart.check_returncode()
        for name in ("ready.png", "verdict.png", "drag.png", "resized.png", "reopened.png", "restart.png"):
            require((proof / name).stat().st_size, f"Empty {name}")
        print("PASS panel, F9 and red X")

        if not gui.FindWindow("Shell_TrayWnd", None):
            print("verified-unreachable: no Explorer taskbar for shortcut, relaunch and tray Quit")
            return 2

        subprocess.run(doctor, stdout=log, stderr=log, check=True)
        # Explorer automation needs a fresh COM apartment after WebView2 exits.
        subprocess.run([sys.executable, "-uB", __file__, "--desktop"], stdout=log, stderr=log, check=True)
    if not generated:
        print("PARTIAL: generated game activation and question focus unavailable")
        return 2
    print("PASS")
    return 0


def main():
    if sys.argv[1:2] == ["--desktop"]:
        from desktop import check_desktop
        from verify_screen import verification_monitor
        with verification_monitor() as monitor:
            check_desktop(BUILD, monitor)
        return 0

    if sys.argv[1:2] in (["--restart"], ["--popup"]):
        from verify_screen import verification_monitor
        with verification_monitor() as monitor:
            return 0 if replay(Path(sys.argv[2]), monitor, sys.argv[1]) else 2

    audit = ROOT / ".audit"
    audit.mkdir(exist_ok=True)
    proof = Path(tempfile.mkdtemp(prefix="overlay-", dir=audit))
    print(proof, flush=True)
    with ((proof / "run.log").open("w", encoding="utf-8", buffering=1) as log,
          redirect_stdout(log), redirect_stderr(log)):
        print(sys.executable, sys.argv, ROOT)
        try:
            return drive(proof, log)
        except Exception:
            traceback.print_exc()
            print("FAIL")
            return 1


if __name__ == "__main__":
    sys.exit(main())
