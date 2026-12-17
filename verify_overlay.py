"""Replay a recorded item at the hook callback without sending keys or using the clipboard."""

import argparse
import ctypes as c
from ctypes import wintypes as w
import json
from pathlib import Path
import time
import tkinter as tk

from PIL import ImageGrab

from hotkey import CopyHook, F9, KeyEvent, user
from overlay import Overlay


class Recording:
    area = 20, 40, 1280, 720

    def __init__(self):
        self.sequence_number = 1
        self.reads = 0
        self.forwarded = 0

    def game(self):
        return 42

    def in_scope(self, panel):
        return self.area is not None

    def client(self, panel):
        return self.area

    def sequence(self):
        return self.sequence_number

    def read(self, pid, sequence):
        self.reads += 1
        return Path("fixtures/belt.txt").read_text(encoding="utf-8")

    def forward(self, *args):
        self.forwarded += 1
        return 0


def screenshot(overlay, path):
    root = overlay.root
    root.update()
    root.after(250, root.quit)
    root.mainloop()
    image = ImageGrab.grab(window=int(root.frame(), 16))
    view = overlay.transcript
    left, top = view.winfo_x(), view.winfo_y()
    transcript = image.crop((left, top, left + view.winfo_width(), top + view.winfo_height()))
    low, high = transcript.convert("L").getextrema()
    if high - low < 100:
        raise RuntimeError("Empty chat screenshot")
    image.save(path)


def wait_for(overlay, expected, answers=0):
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        overlay.root.update()
        visible = overlay.transcript.get("1.0", "end")
        if visible.count("CODEX\n") == answers and all(word in visible.rsplit("CODEX\n", 1)[-1]
                                                       for word in expected):
            return visible
        if "…" not in visible and ("YOU\n" in visible or "Ctrl+C" not in visible):
            raise RuntimeError(visible)
        time.sleep(0.02)
    raise RuntimeError(f"Missing {expected} in {visible}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, default=Path("fixtures/stormweaver.xml"), nargs="?")
    parser.add_argument("--chat", action="store_true", help="also send a real question to Codex")
    args = parser.parse_args()
    folder = Path(".audit")
    folder.mkdir(exist_ok=True)
    recording = Recording()
    hook = CopyHook(recording)
    root = tk.Tk()
    try:
        overlay = Overlay(root, args.build, hook)
        root.update()

        def key(vk, up=False):
            event = KeyEvent(vk, 0, 128 if up else 0, 0, 0)
            hook.callback(0, 0x101 if up else 0x100, c.addressof(event))

        def check(bounds):
            root.after(120, root.quit)
            root.mainloop()
            hwnd = overlay.panel.hwnd
            if user.GetForegroundWindow() == hwnd.value:
                raise RuntimeError("Gear Check took focus")
            if bool(user.IsWindowVisible(hwnd)) != bool(bounds):
                raise RuntimeError(f"Expected panel bounds {bounds}")
            if bounds:
                rect = w.RECT()
                if not user.GetWindowRect(hwnd, c.byref(rect)):
                    raise c.WinError(c.get_last_error())
                actual = rect.left, rect.top, rect.right, rect.bottom
                if actual != bounds:
                    raise RuntimeError(f"Expected {bounds}, got {actual}")

        def toggle():
            key(F9)
            key(F9)
            key(F9, up=True)

        check(None)
        toggle()
        check((36, 56, 446, 576))
        screenshot(overlay, folder / "ready.png")
        recording.area = 100, 90, 800, 480
        check((115, 105, 525, 555))
        recording.area = None
        check(None)
        toggle()
        check(None)
        recording.area = 20, 40, 1280, 720
        check((36, 56, 446, 576))
        toggle()
        check(None)
        for vk, up in [(162, False), (67, False), (67, False), (67, True), (162, True)]:
            key(vk, up)
        recording.sequence_number += 1
        visible = wait_for(overlay, ["Havoc Strap", "BETTER", "Onslaught Tether", "+86"])
        check((36, 56, 446, 576))
        toggle()
        check(None)
        toggle()
        check((36, 56, 446, 576))
        screenshot(overlay, folder / "verdict.png")
        if args.chat:
            overlay.question.insert(0, "Which belt wins? Include both names and the life gain in digits.")
            overlay.send.invoke()
            wait_for(overlay, ["Havoc Strap", "Onslaught Tether", "36"], answers=1)
            screenshot(overlay, folder / "chat.png")
            overlay.question.insert(0, "Double the life gain you just gave me. Answer in digits.")
            overlay.send.invoke()
            visible = wait_for(overlay, ["72"], answers=2)
            screenshot(overlay, folder / "follow-up.png")
        print(json.dumps(dict(build=str(args.build), reads=recording.reads, forwarded=recording.forwarded)))
        print(visible)
        if recording.reads != 1 or recording.forwarded != 20 or visible.count("BETTER") != 1:
            raise RuntimeError("Expected one read, twenty passed events and one verdict")
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
