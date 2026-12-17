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
from verify_screen import click_close, panel_bounds, verification_monitor


class Recording:
    def __init__(self, area):
        self.area = area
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


def check_table(overlay):
    view = overlay.transcript
    for value in ("Effective Hit Pool", "+86", "+36", "-3.9"):
        index = view.search(value, "1.0")
        if not index or not view.bbox(index):
            raise RuntimeError(f"{value} is outside the visible comparison")


def wait_for(overlay, expected, answers=0):
    deadline = time.monotonic() + 110
    while time.monotonic() < deadline:
        overlay.root.update()
        view = overlay.transcript
        lines = []
        for kind, value, _ in view.dump("1.0", "end", text=True, window=True):
            if kind == "window":
                header = view.nametowidget(value)
                lines.extend(header.itemcget(i, "text") + "\n" for i in header.find_all()
                             if header.type(i) == "text")
            else:
                lines.append(value)
        visible = "".join(lines)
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
    with verification_monitor() as monitor:
        replay(args, monitor)


def replay(args, monitor):
    folder = Path(".audit")
    folder.mkdir(exist_ok=True)
    area = monitor.client(20, 40, 2560, 1440)
    bounds = panel_bounds(area)
    panel_height = bounds[3] - bounds[1]
    small = monitor.client(100, 90, 800, min(480, panel_height - 1))
    small_bounds = panel_bounds(small)
    print("Recorded clients", area, small)
    recording = Recording(area)
    hook = CopyHook(recording)
    root = tk.Tk()
    try:
        overlay = Overlay(root, args.build, hook)
        monitor.place("Hidden panel", hook.panel)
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
            if not user.IsWindow(hwnd):
                raise RuntimeError("Gear Check exited instead of hiding")
            if bool(user.IsWindowVisible(hwnd)) != bool(bounds):
                raise RuntimeError(f"Expected panel bounds {bounds}")
            monitor.check("Visible panel" if bounds else "Hidden panel", hook.panel, bounds)

        def toggle():
            key(F9)
            key(F9)
            key(F9, up=True)

        check(None)
        toggle()
        check(bounds)
        screenshot(overlay, folder / "ready.png")
        recording.area = small
        check(small_bounds)
        recording.area = None
        check(None)
        toggle()
        check(None)
        recording.area = area
        check(bounds)
        click_close(overlay)
        check(None)
        toggle()
        check(bounds)
        toggle()
        check(None)
        for vk, up in [(162, False), (67, False), (67, False), (67, True), (162, True)]:
            key(vk, up)
        recording.sequence_number += 1
        visible = wait_for(overlay, ["Havoc Strap", "BETTER", "Onslaught Tether",
                                     "Effective Hit Pool\t611\t697\t+86", "Life\t544\t580\t+36",
                                     "Fire Resistance\t-19%\t1%\t+20%", "Cold Resistance\t-32%\t-12%\t+20%",
                                     "Mana Regen/s\t38.4\t34.5\t-3.9"])
        check(bounds)
        toggle()
        check(None)
        toggle()
        check(bounds)
        screenshot(overlay, folder / "verdict.png")
        check_table(overlay)
        recording.area = small
        check(small_bounds)
        screenshot(overlay, folder / "verdict-small.png")
        check_table(overlay)
        recording.area = area
        check(bounds)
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
        if recording.reads != 1 or recording.forwarded != 23 or visible.count("BETTER") != 1:
            raise RuntimeError("Expected one read, twenty-three passed events and one verdict")
    finally:
        if hook.panel is None or user.IsWindow(w.HWND(hook.panel)):
            root.destroy()


if __name__ == "__main__":
    main()
