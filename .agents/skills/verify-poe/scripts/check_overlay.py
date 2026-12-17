#!/usr/bin/env python
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import ctypes as c
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

ROOT = Path.cwd()
BUILD = Path("fixtures/stormweaver.xml")
sys.path.insert(0, str(ROOT))


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


@contextmanager
def game_window():
    import win32api
    import win32con
    import win32gui as gui
    import win32process

    previous = gui.GetForegroundWindow()
    game = gui.WNDCLASS()
    game.lpszClassName = "POEWindowClass"
    game.hInstance = win32api.GetModuleHandle(None)
    game.lpfnWndProc = gui.DefWindowProc
    atom = gui.RegisterClass(game)
    hwnd = gui.CreateWindow(atom, "Path of Exile 2", win32con.WS_POPUP | win32con.WS_VISIBLE,
                            0, 0, 960, 820, 0, 0, game.hInstance, None)

    def activate(target):
        current = win32api.GetCurrentThreadId()
        other = win32process.GetWindowThreadProcessId(previous)[0]
        win32process.AttachThreadInput(current, other, True)
        try:
            gui.SetForegroundWindow(target)
        finally:
            win32process.AttachThreadInput(current, other, False)

    try:
        try:
            if gui.GetForegroundWindow() != hwnd:
                activate(hwnd)
        except win32api.error as error:
            if error.winerror != 5 or error.funcname != "AttachThreadInput":
                raise
            print("verified-unreachable: generated game activation and question focus:", error)
            yield None
        else:
            print("Generated game HWND", hwnd, "previous foreground", previous)
            yield hwnd
    finally:
        try:
            if gui.GetForegroundWindow() == hwnd and gui.IsWindow(previous):
                activate(previous)
        finally:
            gui.DestroyWindow(hwnd)
            gui.UnregisterClass(atom, game.hInstance)


def replay(proof):
    import tkinter as tk
    import win32gui as gui
    from hotkey import CopyHook, F9, KeyEvent, Windows, window_pid
    from overlay import Overlay
    from verify_overlay import Recording, check_table, screenshot, wait_for

    class Game(Recording, Windows):
        game = Windows.game
        in_scope = Windows.in_scope
        client = Windows.client

    recording = Game()
    hook = CopyHook(recording)

    def press(*keys):
        for vk in (*keys, keys[-1]):
            event = KeyEvent(vk)
            hook.callback(0, 0x100, c.addressof(event))
        for vk in reversed(keys):
            event = KeyEvent(vk, 0, 128)
            hook.callback(0, 0x101, c.addressof(event))

    def check(action, visible):
        root.after(150, root.quit)
        root.mainloop()
        foreground = gui.GetForegroundWindow()
        print(action, "panel", panel, "visible", gui.IsWindowVisible(panel), "foreground", foreground)
        require(gui.IsWindow(panel) and bool(gui.IsWindowVisible(panel)) == visible, action)
        require(foreground == expected, f"Foreground changed during {action}")
        if visible:
            left, top, right, bottom = gui.GetWindowRect(panel)
            print("Panel bounds", left, top, right, bottom)
            require((left, top, right, bottom) == (26, 47, 562, 773), "Wrong Reliquary bounds")

    root = tk.Tk()
    try:
        app = Overlay(root, BUILD, hook)
        root.update()
        panel = hook.panel
        with game_window() as game:
            if game:
                require(recording.game() == window_pid(game), "Generated game is not foreground")
                expected = game
            else:
                expected = gui.GetForegroundWindow()
                require(expected and expected != panel, "No external foreground window")
                print("Recorded game bounds, external foreground", expected)
                hook.windows = recording = Recording()
                recording.area = 0, 0, 960, 820
            check("Startup", False)
            press(F9)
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
            for event in ("<Motion>", "<Button-1>", "<ButtonRelease-1>"):
                app.canvas.event_generate(event, x=484, y=90)
            check("Red X", False)
            press(F9)
            check("F9 after red X", True)
            check_table(app)
            screenshot(app, proof / "reopened.png")
            if not game:
                print("PASS recorded bounds, external foreground preserved")
                return False
            app.question.event_generate("<Button-1>", x=10, y=10)
            root.update()
            print("Question click foreground", gui.GetForegroundWindow())
            require(gui.GetForegroundWindow() == panel, "Question field did not take focus")
            gui.SetForegroundWindow(game)
            print("PASS generated game retained focus until question click")
            return True
    finally:
        if hook.panel is None or gui.IsWindow(hook.panel):
            root.destroy()


def drive(proof, log):
    if sys.platform != "win32":
        print("verified-unreachable: panel and shortcut require a Windows desktop")
        return 2

    import win32gui as gui
    if not gui.GetForegroundWindow():
        print("verified-unreachable: no foreground window for the panel or desktop launch")
        return 2

    doctor = [sys.executable, "-B", "verify.py", "--doctor", BUILD]
    subprocess.run(doctor, stdout=log, stderr=log, check=True)
    generated = replay(proof)
    for name in ("ready.png", "verdict.png", "reopened.png"):
        require((proof / name).stat().st_size, f"Empty {name}")
    print("PASS panel, F9 and red X")

    if not gui.FindWindow("Shell_TrayWnd", None):
        print("verified-unreachable: no Explorer taskbar for shortcut, relaunch and tray Quit")
        return 2

    from desktop import check_desktop
    subprocess.run(doctor, stdout=log, stderr=log, check=True)
    check_desktop(BUILD)
    if not generated:
        print("PARTIAL: generated game activation and question focus unavailable")
        return 2
    print("PASS")
    return 0


def main():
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
