"""Replay a recorded item at the hook callback without sending keys or using the clipboard."""

import argparse
import atexit
from concurrent.futures import Future
import ctypes as c
from ctypes import wintypes as w
import gc
import io
import json
from pathlib import Path
from threading import Event
import time

from PIL import Image, ImageOps

from hotkey import CopyHook, F9, KeyEvent, user
from overlay import Overlay
from verify_screen import panel_bounds, physical_pixels, verification_monitor, window_rect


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


def freeze_imports():
    # Keep imported modules out of Python.NET's repeated full collections at shutdown.
    gc.collect()
    gc.freeze()
    atexit.register(gc.unfreeze)  # Python.NET registers unload later, so it runs first.


def drive(app, monitor, journey, *, listen=False, warm=True):
    result = Future()

    def replay():
        try:
            with physical_pixels():
                if not app.window.events.loaded.wait(30):
                    raise RuntimeError("WebView2 did not load")
                print("Renderer", app.window.gui.renderer)
                assert app.window.gui.renderer == "edgechromium"
                wait(lambda: app.window.evaluate_js("!!statusData"), "page ready")
                monitor.check("Hidden window", app.hook.panel)
                result.set_result(journey())
        except BaseException as error:
            result.set_exception(error)
        finally:
            app.quit()

    app.run(replay=replay, monitor=monitor, listen=listen, warm=warm)
    return result.result()


def wait(predicate, label, timeout=65):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        time.sleep(.005)
    raise RuntimeError("Timed out waiting for " + label)


def wait_tick(app, label):
    tick = Event()

    def synced(sender, event):
        tick.set()

    app.timer.Tick += synced
    try:
        if not tick.wait(3):
            raise RuntimeError(f"No UI tick after {label}")
    finally:
        app.timer.Tick -= synced


def wait_panel(app, bounds, label):
    panel = app.hook.panel

    def positioned():
        return (bool(user.IsWindowVisible(w.HWND(panel))) == bool(bounds)
                and (bounds is None or window_rect(panel) == bounds))

    wait(positioned, f"{label} at {bounds}", 3)
    wait_tick(app, label)
    if not positioned():
        raise RuntimeError(f"{label} moved from {bounds} on next sync")


def wait_promise(app, expression):
    done = Future()
    app.window.evaluate_js(f"({expression}).then(() => true)", done.set_result)
    if done.result(timeout=3) is not True:
        raise RuntimeError(f"WebView2 rejected {expression}")


def click(app, title):
    script = """[...document.querySelectorAll('button,summary')].find(el =>
        el.offsetWidth && !el.disabled && (el.getAttribute('aria-label') || el.innerText.trim().split('\\n')[0]) === %s)""" % json.dumps(title)
    wait(lambda: app.window.evaluate_js("!!" + script), title, 10)
    app.window.evaluate_js(script + ".click()")


def send_input(app, method, **params):
    from System import Action
    native = app.window.native
    call = None

    def dispatch():
        nonlocal call
        call = native.webview.CoreWebView2.CallDevToolsProtocolMethodAsync("Input." + method, json.dumps(params))

    native.Invoke(Action(dispatch))
    if not call.Wait(3000):
        raise RuntimeError("WebView2 input timed out")


def mouse(app, kind, x, y):
    send_input(app, "dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1,
               buttons=0 if kind == "mouseReleased" else 1)
    wait_promise(app, "queue")
    wait(app.events.empty, kind, 3)
    wait_tick(app, kind)


def drag(app, dx, dy, *, x=190, y=28, held=None):
    ratio = app.window.evaluate_js("devicePixelRatio")
    zoom = app.window.evaluate_js("innerWidth") / 536
    mouse(app, "mousePressed", x * zoom, y * zoom)
    mouse(app, "mouseMoved", x * zoom + dx / ratio, y * zoom + dy / ratio)
    if held:
        held()
    mouse(app, "mouseReleased", x * zoom, y * zoom)


def grab_panel(rect):
    from System.Drawing import Bitmap, Graphics
    from System.Drawing.Imaging import ImageFormat
    from System.IO import MemoryStream

    left, top, right, bottom = rect
    with Bitmap(right - left, bottom - top) as bitmap, MemoryStream() as stream:
        with Graphics.FromImage(bitmap) as graphics:
            graphics.CopyFromScreen(left, top, 0, 0, bitmap.Size)
        bitmap.Save(stream, ImageFormat.Bmp)
        image = Image.open(io.BytesIO(stream.ToArray()))
        image.load()
        return image


def screenshot(app, path):
    wait_promise(app, """Promise.allSettled(document.getAnimations().map(a => a.finished))
        .then(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))""")
    c.OleDLL("dwmapi").DwmFlush()
    with verification_monitor() as monitor:
        until = time.monotonic() + 3
        while True:
            rect = window_rect(app.hook.panel)
            monitor.check(path.name, app.hook.panel, rect)
            assert user.IsWindowVisible(app.panel.hwnd)
            style = user.GetWindowLongW(app.panel.hwnd, -20)
            assert style & 8, "Panel is not topmost"
            assert style & 0x08000000, f"Panel can take focus on show (exstyle {style:#x})"
            image = grab_panel(rect)
            # Rounded corners can expose desktop pixels in a blank capture.
            painted = (image.size == app.panel.bounds[2:]
                       and ImageOps.crop(image, border=8).getcolors(150) is None)
            if painted or time.monotonic() >= until:
                break
            time.sleep(.02)
    assert image.size == app.panel.bounds[2:]
    image.save(path, compress_level=1)
    assert len(image.getcolors(1000000)) > 150, "Blank WebView2 capture"
    assert painted, "Blank WebView2 interior"


def check_table(app):
    assert app.window.evaluate_js("""[...document.querySelectorAll('tbody tr')].length >= 5 &&
        [...document.querySelectorAll('td')].every(el => el.scrollWidth <= el.clientWidth + 1) &&
        document.querySelector('main').scrollWidth <= document.querySelector('main').clientWidth + 1""")


def wait_for(app, expected, answers=0):
    def match():
        nonlocal text
        text = app.window.evaluate_js("document.body.innerText")
        return all(value in text for value in expected) and sum("answer" in t for t in app.turns) >= answers

    text = ""
    wait(match, str(expected), timeout=110 if answers else 65)
    return text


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
    overlay = Overlay(args.build, hook)

    def journey():
        def key(vk, up=False):
            event = KeyEvent(vk, 0, 128 if up else 0, 0, 0)
            hook.callback(0, 0x101 if up else 0x100, c.addressof(event))

        def check(bounds):
            label = "Visible panel" if bounds else "Hidden panel"
            wait_panel(overlay, bounds, label)
            hwnd = overlay.panel.hwnd
            if user.GetForegroundWindow() == hwnd.value:
                raise RuntimeError("Gear Check took focus")
            if not user.IsWindow(hwnd):
                raise RuntimeError("Gear Check exited instead of hiding")
            if bool(user.IsWindowVisible(hwnd)) != bool(bounds):
                raise RuntimeError(f"Expected panel bounds {bounds}")
            monitor.check(label, hook.panel, bounds)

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
        overlay.window.evaluate_js("document.getElementById('hide').click()")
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
            overlay.window.evaluate_js('document.querySelector("#question").value = ' + json.dumps("Which belt wins? Include both names and the life gain in digits.") +
                                       '; document.querySelector("form").requestSubmit()')
            wait_for(overlay, ["Havoc Strap", "Onslaught Tether", "36"], answers=1)
            screenshot(overlay, folder / "chat.png")
            overlay.window.evaluate_js('document.querySelector("#question").value = ' + json.dumps("Double the life gain you just gave me. Answer in digits.") +
                                       '; document.querySelector("form").requestSubmit()')
            visible = wait_for(overlay, ["72"], answers=2)
            screenshot(overlay, folder / "follow-up.png")
        print(json.dumps(dict(build=str(args.build), reads=recording.reads, forwarded=recording.forwarded)))
        print(visible)
        if recording.reads != 1 or recording.forwarded != 23 or visible.count("BETTER") != 1:
            raise RuntimeError("Expected one read, twenty-three passed events and one verdict")

    drive(overlay, monitor, journey)


if __name__ == "__main__":
    freeze_imports()
    main()
